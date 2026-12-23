"""Catálogo SNIES: el coordinador carga el listado actualizado de instituciones y programas."""

import datetime
import logging

from django.contrib import messages
from django.core.files.base import ContentFile
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from apps.catalogos import snies
from apps.catalogos.models import CargaSnies, EstadoCarga, Institucion, Programa
from apps.catalogos.tasks import importar_snies
from apps.nucleo.models import RegistroAuditoria
from apps.nucleo.red import ip_cliente
from apps.postulaciones import cargue_seguro

from .permisos import coordinador_requerido

logger = logging.getLogger(__name__)

TAMANO_MAXIMO = 20 * 1024 * 1024  # 20 MB; el listado completo pesa unos 8 MB
FIRMA_XLSX = b"PK\x03\x04"
# Una carga tarda menos de un minuto. Pasado este tiempo se da por perdida y se permite otra.
ESPERA_MAXIMA = datetime.timedelta(minutes=10)


def _en_proceso() -> bool:
    return CargaSnies.objects.filter(
        estado=EstadoCarga.EN_PROCESO, creado_en__gte=timezone.now() - ESPERA_MAXIMA
    ).exists()


@coordinador_requerido
@require_GET
def catalogo(request: HttpRequest) -> HttpResponse:
    return render(
        request,
        "gestor/catalogo.html",
        {
            "programas": Programa.objects.filter(activo=True).count(),
            "instituciones": Institucion.objects.filter(programas__activo=True).distinct().count(),
            "cargas": CargaSnies.objects.select_related("subido_por")[:10],
            "en_proceso": _en_proceso(),
        },
    )


@coordinador_requerido
@require_GET
def descargar(request: HttpRequest) -> HttpResponse:
    """Excel con los programas que hoy pueden elegir los estudiantes."""
    contenido = snies.exportar()
    RegistroAuditoria.objects.create(
        usuario=request.user,
        accion="catalogo.descargar_snies",
        objeto_tipo="catalogos.Programa",
        objeto_id="",
        ip=ip_cliente(request),
    )
    respuesta = HttpResponse(
        contenido,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    nombre = f"Programas SNIES FOEST {timezone.localdate():%Y-%m-%d}.xlsx"
    respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return respuesta


def _error(archivo) -> str:
    """Por qué no se recibe el archivo, o vacío si está bien."""
    if archivo is None:
        return "Elija el archivo de Excel del SNIES"
    if archivo.size > TAMANO_MAXIMO:
        return "El archivo supera 20 MB"
    if not archivo.name.lower().endswith(".xlsx") or archivo.read(4) != FIRMA_XLSX:
        return "Debe ser un archivo de Excel (.xlsx)"
    if _en_proceso():
        return "Ya hay una carga en proceso. Espere a que termine"
    return ""


@coordinador_requerido
@require_POST
def cargar(request: HttpRequest) -> HttpResponse:
    archivo = request.FILES.get("archivo")
    if error := _error(archivo):
        messages.error(request, error)
        return redirect("gestor:catalogo")
    archivo.seek(0)
    contenido = archivo.read()
    try:
        cargue_seguro.escanear(contenido)
    except cargue_seguro.ArchivoRechazado as rechazo:
        messages.error(request, str(rechazo))
        return redirect("gestor:catalogo")
    except cargue_seguro.AntivirusNoDisponible:
        messages.error(request, "El antivirus no responde. Intente de nuevo en unos minutos")
        return redirect("gestor:catalogo")
    carga = CargaSnies(nombre_original=archivo.name[:255], subido_por=request.user)
    carga.archivo.save("listado.xlsx", ContentFile(contenido), save=False)
    carga.save()
    RegistroAuditoria.objects.create(
        usuario=request.user,
        accion="catalogo.cargar_snies",
        objeto_tipo="catalogos.CargaSnies",
        objeto_id=str(carga.pk),
        despues={"archivo": carga.nombre_original},
        ip=ip_cliente(request),
    )
    transaction.on_commit(lambda: _encolar(carga.pk))
    messages.success(request, "Archivo recibido. La carga tarda alrededor de un minuto")
    return redirect("gestor:catalogo")


def _encolar(carga_id) -> None:
    try:
        importar_snies.delay(str(carga_id))
    except Exception:  # noqa: BLE001 - sin cola (Redis caído) la carga no puede empezar
        logger.exception("No se pudo encolar la carga del SNIES %s", carga_id)
        CargaSnies.objects.filter(pk=carga_id).update(
            estado=EstadoCarga.FALLIDA,
            mensaje="El servicio de tareas no responde. Intente de nuevo en unos minutos",
        )
