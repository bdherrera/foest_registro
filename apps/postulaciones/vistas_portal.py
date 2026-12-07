"""Portal del beneficiario: iniciar la postulación, cargar soportes y enviarla."""

from pathlib import PurePath

from django.contrib import messages
from django.http import FileResponse, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET, require_POST

from apps.convocatorias.models import Convocatoria, EstadoConvocatoria, TipoBeneficio, Tramite
from apps.nucleo.estados import TransicionNoPermitida
from apps.nucleo.models import RegistroAuditoria

from . import servicios
from .estados import maquina_documento, maquina_postulacion
from .formularios import RadicadoForm
from .models import Archivo, DocumentoRequerido, EstadoDocumento, EstadoPostulacion, Postulacion
from .permisos import persona_requerida

D = EstadoDocumento
P = EstadoPostulacion
# Beneficios que el beneficiario puede pedir desde el portal.
BENEFICIOS_PORTAL = (TipoBeneficio.MATRICULA, TipoBeneficio.TRANSPORTE)


def _convocatoria_abierta() -> Convocatoria | None:
    hoy = timezone.localdate()
    return (
        Convocatoria.objects.filter(
            estado=EstadoConvocatoria.ABIERTA, fecha_apertura__lte=hoy, fecha_cierre__gte=hoy
        )
        .order_by("fecha_cierre")
        .first()
    )


def _mi_postulacion(request: HttpRequest, pk) -> Postulacion:
    return get_object_or_404(
        Postulacion.objects.select_related("convocatoria", "regimen"),
        pk=pk,
        persona=request.persona,
    )


@persona_requerida
@require_GET
def inicio(request: HttpRequest) -> HttpResponse:
    postulaciones = request.persona.postulaciones.select_related("convocatoria").order_by(
        "-convocatoria__periodo"
    )
    convocatoria = _convocatoria_abierta()
    propuesta = None
    activa = (
        postulaciones.filter(convocatoria=convocatoria)
        .exclude(estado__in=servicios.ESTADOS_PERMITEN_NUEVA)
        .exists()
    )
    if convocatoria and not activa:
        try:
            propuesta = servicios.proponer_tramite(request.persona, convocatoria)
        except servicios.ReglaIncumplida:
            convocatoria = None
    else:
        convocatoria = None
    return render(
        request,
        "portal/inicio.html",
        {
            "postulaciones": postulaciones,
            "convocatoria": convocatoria,
            "propuesta": propuesta,
            "tramite_propuesto": Tramite(propuesta.tramite).label if propuesta else "",
            "es_nueva_oportunidad": bool(
                convocatoria and postulaciones.filter(convocatoria=convocatoria).exists()
            ),
            "beneficios": [(b.value, b.label) for b in BENEFICIOS_PORTAL],
        },
    )


@persona_requerida
@require_POST
def nueva(request: HttpRequest) -> HttpResponse:
    convocatoria = _convocatoria_abierta()
    if convocatoria is None:
        messages.error(request, "No hay una convocatoria abierta")
        return redirect("portal:inicio")
    validos = {b.value for b in BENEFICIOS_PORTAL}
    beneficios = [b for b in request.POST.getlist("beneficios") if b in validos]
    try:
        postulacion = servicios.crear_postulacion(request.persona, convocatoria, beneficios)
    except servicios.ReglaIncumplida as error:
        messages.error(request, str(error))
        return redirect("portal:inicio")
    return redirect("portal:postulacion", pk=postulacion.pk)


def _puede_cargar(documento: DocumentoRequerido) -> bool:
    estado_postulacion = documento.postulacion.estado
    if estado_postulacion == P.BORRADOR:
        return documento.estado in (D.PENDIENTE, D.EN_REVISION)
    if estado_postulacion == P.SUBSANACION:
        return documento.estado == D.SUBSANABLE
    return False


@persona_requerida
@require_GET
def postulacion(request: HttpRequest, pk) -> HttpResponse:
    postulacion = _mi_postulacion(request, pk)
    documentos = list(
        postulacion.documentos.select_related("requisito__tipo_documento", "archivo").order_by(
            "-requisito__obligatorio", "requisito__tipo_documento__nombre"
        )
    )
    filas = [(d, _puede_cargar(d)) for d in documentos]
    obligatorios = [d for d in documentos if d.requisito.obligatorio]
    cargados = [d for d in obligatorios if d.archivo_id]
    return render(
        request,
        "portal/postulacion.html",
        {
            "postulacion": postulacion,
            "filas": filas,
            "total_obligatorios": len(obligatorios),
            "total_cargados": len(cargados),
            "en_borrador": postulacion.estado == P.BORRADOR,
            "en_subsanacion": postulacion.estado == P.SUBSANACION,
            "beneficios": postulacion.beneficios.all(),
            "admite_radicado": postulacion.estado in servicios.ESTADOS_ADMITEN_RADICADO,
            "radicado_form": RadicadoForm(
                initial={
                    "numero_radicado": postulacion.numero_radicado,
                    "fecha_radicado": postulacion.fecha_radicado,
                    "numero_carpeta": postulacion.numero_carpeta,
                }
            ),
        },
    )


@persona_requerida
@require_POST
def cargar(request: HttpRequest, pk) -> HttpResponse:
    documento = get_object_or_404(
        DocumentoRequerido.objects.select_related("postulacion", "requisito__tipo_documento"),
        pk=pk,
        postulacion__persona=request.persona,
    )
    subido = request.FILES.get("archivo")
    if subido is None:
        messages.error(request, "Elija un archivo para cargar")
    elif not _puede_cargar(documento):
        messages.error(request, "Este documento no admite un archivo nuevo en este momento")
    else:
        try:
            servicios.cargar_archivo(documento, subido, request.user)
            messages.success(request, f"Se cargó {documento.requisito.tipo_documento}")
        except (servicios.ReglaIncumplida, TransicionNoPermitida) as error:
            messages.error(request, str(error))
    return redirect("portal:postulacion", pk=documento.postulacion_id)


@persona_requerida
@require_POST
def reemplazar(request: HttpRequest, pk) -> HttpResponse:
    """Un documento reutilizado de otro periodo vuelve a pedirse (por ejemplo, cambió la cédula)."""
    documento = get_object_or_404(DocumentoRequerido, pk=pk, postulacion__persona=request.persona)
    try:
        maquina_documento.transicionar(documento, D.PENDIENTE, request.user)
    except TransicionNoPermitida as error:
        messages.error(request, str(error))
    return redirect("portal:postulacion", pk=documento.postulacion_id)


@persona_requerida
@require_POST
def enviar(request: HttpRequest, pk) -> HttpResponse:
    postulacion = _mi_postulacion(request, pk)
    destino = {P.BORRADOR: P.PRESENTADA, P.SUBSANACION: P.EN_REVISION}.get(postulacion.estado)
    if destino is None:
        messages.error(request, "La postulación ya fue enviada")
        return redirect("portal:postulacion", pk=pk)
    try:
        maquina_postulacion.transicionar(postulacion, destino, request.user)
        messages.success(
            request,
            "Postulación enviada. Ahora radique la carpeta física en la Alcaldía y registre aquí "
            "el número de radicado.",
        )
    except TransicionNoPermitida as error:
        messages.error(request, str(error))
    return redirect("portal:postulacion", pk=pk)


@persona_requerida
@require_POST
def radicado(request: HttpRequest, pk) -> HttpResponse:
    postulacion = _mi_postulacion(request, pk)
    form = RadicadoForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Revise el número y la fecha del radicado")
        return redirect("portal:postulacion", pk=pk)
    try:
        servicios.registrar_radicado(
            postulacion,
            form.cleaned_data["numero_radicado"],
            form.cleaned_data["fecha_radicado"],
            request.user,
            form.cleaned_data["numero_carpeta"],
            ip=request.META.get("REMOTE_ADDR"),
        )
    except (servicios.ReglaIncumplida, TransicionNoPermitida) as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Radicado registrado. FOEST lo verificará con su carpeta física.")
    return redirect("portal:postulacion", pk=pk)


@persona_requerida
@require_GET
@xframe_options_sameorigin
def ver_archivo(request: HttpRequest, pk) -> HttpResponse:
    """El beneficiario solo ve sus propios archivos."""
    archivo = get_object_or_404(Archivo, pk=pk, persona=request.persona)
    RegistroAuditoria.objects.create(
        usuario=request.user,
        accion="archivo.ver",
        objeto_tipo="postulaciones.Archivo",
        objeto_id=str(archivo.pk),
        ip=request.META.get("REMOTE_ADDR"),
    )
    sufijo = PurePath(archivo.archivo.name).suffix
    nombre = f"{archivo.tipo_documento.codigo}-v{archivo.version}{sufijo}"
    respuesta = FileResponse(archivo.archivo.open("rb"), content_type=archivo.tipo_mime)
    respuesta["Content-Disposition"] = f'inline; filename="{nombre}"'
    respuesta["Cache-Control"] = "private, no-store"
    respuesta["X-Content-Type-Options"] = "nosniff"
    return respuesta
