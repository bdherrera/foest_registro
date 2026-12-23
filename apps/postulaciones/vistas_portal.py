"""Portal del beneficiario: iniciar la postulación, cargar soportes y enviarla."""

import logging
from dataclasses import dataclass
from pathlib import PurePath

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET, require_POST

from apps.convocatorias.models import Convocatoria, EstadoConvocatoria, TipoBeneficio, Tramite
from apps.nucleo.estados import TransicionNoPermitida
from apps.nucleo.models import RegistroAuditoria
from apps.nucleo.red import ip_cliente

from . import formulario as formulario_ge
from . import formulario_pdf, servicios
from .estados import (
    convocatoria_abierta,
    datos_completos,
    documentos_completos,
    maquina_documento,
    maquina_postulacion,
)
from .formularios import ConfirmarEnvioForm, ContactoForm, RadicadoForm
from .models import (
    Archivo,
    DatosAcademicos,
    DocumentoRequerido,
    EstadoDocumento,
    EstadoPostulacion,
    Postulacion,
)
from .permisos import persona_requerida

logger = logging.getLogger(__name__)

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
    oferta = _oferta(request.persona)
    if oferta.convocatoria and not postulaciones.exists():
        # Primer ingreso (o nunca se postuló): va directo a empezar el formulario.
        return redirect("portal:empezar")
    return render(
        request,
        "portal/inicio.html",
        {"postulaciones": postulaciones, "aviso": oferta.aviso, **_contexto_oferta(oferta)},
    )


@persona_requerida
@require_GET
def empezar(request: HttpRequest) -> HttpResponse:
    """Primer paso del formulario: el trámite que le corresponde y los beneficios que pide."""
    oferta = _oferta(request.persona)
    if oferta.convocatoria is None:
        return redirect("portal:inicio")
    return render(request, "portal/empezar.html", _contexto_oferta(oferta))


@dataclass
class _Oferta:
    """Convocatoria en la que la persona puede iniciar una postulación, o por qué no puede."""

    convocatoria: Convocatoria | None = None
    propuesta: servicios.Propuesta | None = None
    es_nueva_oportunidad: bool = False
    aviso: str = ""


def _oferta(persona) -> _Oferta:
    convocatoria = _convocatoria_abierta()
    if convocatoria is None:
        return _Oferta(
            aviso="En este momento no hay una convocatoria abierta. Cuando se abra, desde aquí "
            "podrá iniciar su postulación."
        )
    en_convocatoria = persona.postulaciones.filter(convocatoria=convocatoria)
    if en_convocatoria.exclude(estado__in=servicios.ESTADOS_PERMITEN_NUEVA).exists():
        return _Oferta()  # ya tiene una postulación en curso: la ve en la tabla
    try:
        propuesta = servicios.proponer_tramite(persona, convocatoria)
    except servicios.ReglaIncumplida as error:
        logger.warning("No se puede ofrecer la convocatoria %s: %s", convocatoria, error)
        return _Oferta(
            aviso=f"La convocatoria {convocatoria.periodo} todavía no está lista para recibir "
            "postulaciones. Intente más tarde o comuníquese con FOEST."
        )
    return _Oferta(convocatoria, propuesta, en_convocatoria.exists())


def _contexto_oferta(oferta: _Oferta) -> dict:
    propuesta = oferta.propuesta
    return {
        "convocatoria": oferta.convocatoria,
        "propuesta": propuesta,
        "tramite_propuesto": Tramite(propuesta.tramite).label if propuesta else "",
        "es_nueva_oportunidad": oferta.es_nueva_oportunidad,
        "beneficios": [(b.value, b.label) for b in BENEFICIOS_PORTAL],
    }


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
        return documento.estado == D.SUBSANABLE or servicios.es_correccion_sin_enviar(documento)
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
    return render(
        request,
        "portal/postulacion.html",
        {
            "postulacion": postulacion,
            **_contexto_avance(request, postulacion, documentos),
            "faltan_formulario": formulario_ge.faltantes(postulacion),
            "filas": filas,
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


def _contexto_avance(request: HttpRequest, postulacion: Postulacion, documentos: list) -> dict:
    """Pasos y conteo de documentos obligatorios, que cambian con cada cargue."""
    obligatorios = [d for d in documentos if d.requisito.obligatorio]
    cargados = [d for d in obligatorios if d.archivo_id]
    pide_foto, foto = servicios.foto_para_formulario(documentos)
    pasos = _pasos(postulacion, len(cargados), len(obligatorios))
    paso_actual = _paso_actual(request, pasos)
    for paso in pasos:
        paso["actual"] = paso["clave"] == paso_actual
    return {
        "pasos": pasos,
        "paso_actual": paso_actual,
        "total_obligatorios": len(obligatorios),
        "total_cargados": len(cargados),
        "en_borrador": postulacion.estado == P.BORRADOR,
        "falta_foto": pide_foto and foto is None,
    }


@persona_requerida
@require_POST
def cargar(request: HttpRequest, pk) -> HttpResponse:
    documento = get_object_or_404(
        DocumentoRequerido.objects.select_related("postulacion", "requisito__tipo_documento"),
        pk=pk,
        postulacion__persona=request.persona,
    )
    subido = request.FILES.getlist("archivo")
    error = ""
    if not subido:
        error = "Elija un archivo para cargar"
    elif not _puede_cargar(documento):
        error = "Este documento no admite un archivo nuevo en este momento"
    else:
        try:
            servicios.cargar_archivo(documento, subido, request.user)
        except (servicios.ReglaIncumplida, TransicionNoPermitida) as fallo:
            error = str(fallo)
    return _responder_documento(
        request, documento, error, f"Se cargó {documento.requisito.tipo_documento}"
    )


@persona_requerida
@require_POST
def reemplazar(request: HttpRequest, pk) -> HttpResponse:
    """Un documento reutilizado de otro periodo vuelve a pedirse (por ejemplo, cambió la cédula)."""
    documento = get_object_or_404(DocumentoRequerido, pk=pk, postulacion__persona=request.persona)
    error = ""
    try:
        maquina_documento.transicionar(documento, D.PENDIENTE, request.user)
    except TransicionNoPermitida as fallo:
        error = str(fallo)
    return _responder_documento(request, documento, error)


def _responder_documento(
    request: HttpRequest, documento: DocumentoRequerido, error: str, exito: str = ""
) -> HttpResponse:
    """Con JavaScript devuelve solo lo que cambió; sin él, vuelve a la lista de documentos."""
    if request.headers.get("Accept") != "application/json":
        if error:
            messages.error(request, error)
        elif exito:
            messages.success(request, exito)
        return _a_documentos(documento.postulacion_id)

    postulacion = _mi_postulacion(request, documento.postulacion_id)
    documentos = list(postulacion.documentos.select_related("requisito__tipo_documento", "archivo"))
    actual = next(d for d in documentos if d.pk == documento.pk)
    contexto = {"postulacion": postulacion, **_contexto_avance(request, postulacion, documentos)}
    partes = {
        f"documento-{actual.pk}": render_to_string(
            "portal/_documento.html",
            {**contexto, "d": actual, "puede_cargar": _puede_cargar(actual)},
            request,
        )
    }
    if contexto["en_borrador"]:
        partes["pasos"] = render_to_string("portal/_pasos.html", contexto, request)
        partes["descargar-formulario"] = render_to_string(
            "portal/_descargar_formulario.html", contexto, request
        )
        partes["avance"] = render_to_string("portal/_avance.html", contexto, request)
    return JsonResponse({"ok": not error, "mensaje": error or exito, "partes": partes})


@persona_requerida
@require_POST
def enviar(request: HttpRequest, pk) -> HttpResponse:
    postulacion = _mi_postulacion(request, pk)
    destino = {P.BORRADOR: P.PRESENTADA, P.SUBSANACION: P.EN_REVISION}.get(postulacion.estado)
    if destino is None:
        messages.error(request, "La postulación ya fue enviada")
        return redirect("portal:postulacion", pk=pk)
    if destino == P.PRESENTADA and not ConfirmarEnvioForm(request.POST).is_valid():
        messages.error(request, "Revise el resumen y marque la declaración antes de enviar")
        return redirect("portal:resumen", pk=pk)
    try:
        maquina_postulacion.transicionar(postulacion, destino, request.user)
        messages.success(
            request,
            "Postulación enviada. Ahora radique la carpeta física en la Alcaldía y registre aquí "
            "el número de radicado.",
        )
    except TransicionNoPermitida as error:
        messages.error(request, str(error))
        if destino == P.PRESENTADA:
            return redirect("portal:resumen", pk=pk)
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
            ip=ip_cliente(request),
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
        ip=ip_cliente(request),
    )
    sufijo = PurePath(archivo.archivo.name).suffix
    nombre = f"{archivo.tipo_documento.codigo}-v{archivo.version}{sufijo}"
    respuesta = FileResponse(archivo.archivo.open("rb"), content_type=archivo.tipo_mime)
    respuesta["Content-Disposition"] = f'inline; filename="{nombre}"'
    respuesta["Cache-Control"] = "private, no-store"
    respuesta["X-Content-Type-Options"] = "nosniff"
    return respuesta


# --- Mis datos, datos académicos y resumen -----------------------------------------------------


def _academicos(postulacion: Postulacion) -> DatosAcademicos | None:
    return DatosAcademicos.objects.filter(postulacion=postulacion).first()


PASOS_EN_PAGINA = ("datos", "formulario", "documentos")


def _pasos(postulacion, cargados: int, obligatorios: int) -> list[dict]:
    """Los cuatro pasos del asistente con su estado, para guiar al beneficiario.

    Los tres primeros se muestran de a uno en la página de la postulación; el cuarto es el
    resumen antes de enviar.
    """
    contacto = postulacion.persona.contactos.exists()
    base = reverse("portal:postulacion", args=[postulacion.pk])
    return [
        {"clave": "datos", "nombre": "Mis datos", "hecho": contacto, "url": f"{base}?paso=datos"},
        {
            "clave": "formulario",
            "nombre": "Formulario de solicitud",
            "hecho": not formulario_ge.faltantes(postulacion),
            "url": f"{base}?paso=formulario",
        },
        {
            "clave": "documentos",
            "nombre": f"Documentos ({cargados}/{obligatorios})",
            "hecho": obligatorios > 0 and cargados >= obligatorios,
            "url": f"{base}?paso=documentos",
        },
        {
            "clave": "enviar",
            "nombre": "Revisar y enviar",
            "hecho": postulacion.estado != P.BORRADOR,
            "url": reverse("portal:resumen", args=[postulacion.pk]),
        },
    ]


def _paso_actual(request: HttpRequest, pasos: list[dict]) -> str:
    """El paso pedido en la dirección; si no hay, el primero que falta."""
    pedido = request.GET.get("paso")
    if pedido in PASOS_EN_PAGINA:
        return pedido
    return next(
        (p["clave"] for p in pasos if p["clave"] in PASOS_EN_PAGINA and not p["hecho"]),
        "documentos",
    )


def _a_documentos(pk) -> HttpResponse:
    return redirect(reverse("portal:postulacion", args=[pk]) + "?paso=documentos")


def _volver(request: HttpRequest):
    """Regresa a la postulación desde la que se llegó, si es del usuario."""
    pk = request.POST.get("volver") or request.GET.get("volver")
    if pk:
        try:
            return redirect("portal:postulacion", pk=_mi_postulacion(request, pk).pk)
        except (Http404, ValidationError, ValueError):
            pass
    return redirect("portal:inicio")


def _auditar(request: HttpRequest, accion: str, objeto, antes: dict, despues: dict) -> None:
    RegistroAuditoria.objects.create(
        usuario=request.user,
        accion=accion,
        objeto_tipo=f"{objeto._meta.app_label}.{objeto.__class__.__name__}",
        objeto_id=str(objeto.pk),
        antes=antes,
        despues=despues,
        ip=ip_cliente(request),
    )


def _como_dict(form) -> dict:
    return {campo: str(form.cleaned_data.get(campo) or "") for campo in form.Meta.fields}


@persona_requerida
def mis_datos(request: HttpRequest) -> HttpResponse:
    """Identidad (solo lectura, la corrige FOEST) y datos de contacto editables."""
    persona = request.persona
    contacto = persona.contactos.order_by("-actualizado_en").first()
    if request.method == "POST":
        form = ContactoForm(request.POST, instance=contacto)
        if form.is_valid():
            antes = {c: str(getattr(contacto, c)) for c in form.Meta.fields} if contacto else {}
            contacto = form.save(commit=False)
            contacto.persona = persona
            contacto.save()
            _auditar(request, "contacto.actualizar", contacto, antes, _como_dict(form))
            messages.success(request, "Sus datos de contacto quedaron guardados")
            return _volver(request)
    else:
        inicial = {} if contacto else {"correo_1": request.user.email}
        form = ContactoForm(instance=contacto, initial=inicial)
    return render(
        request,
        "portal/mis_datos.html",
        {"persona": persona, "form": form, "volver": request.GET.get("volver", "")},
    )


@persona_requerida
@require_GET
def resumen(request: HttpRequest, pk) -> HttpResponse:
    """Todo lo que se va a enviar, con lo que falta, antes de confirmar."""
    postulacion = _mi_postulacion(request, pk)
    if postulacion.estado != P.BORRADOR:
        return redirect("portal:postulacion", pk=pk)
    faltantes = [
        m
        for m in (
            convocatoria_abierta(postulacion),
            datos_completos(postulacion),
            documentos_completos(postulacion),
        )
        if m
    ]
    return render(
        request,
        "portal/resumen.html",
        {
            "postulacion": postulacion,
            "persona": request.persona,
            "contacto": request.persona.contactos.order_by("-actualizado_en").first(),
            "academicos": _academicos(postulacion),
            "beneficios": postulacion.beneficios.all(),
            "documentos": postulacion.documentos.select_related(
                "requisito__tipo_documento", "archivo"
            ).order_by("-requisito__obligatorio", "requisito__tipo_documento__nombre"),
            "faltantes": faltantes,
            "form": ConfirmarEnvioForm(),
        },
    )


@persona_requerida
@require_GET
def formulario(request: HttpRequest, pk) -> HttpResponse:
    """Formulario en PDF con los datos y la foto registrados, para imprimir y firmar."""
    postulacion = _mi_postulacion(request, pk)
    faltan = datos_completos(postulacion)
    if faltan:
        messages.error(request, f"Para descargar el formulario: {faltan.lower()}")
        return redirect("portal:postulacion", pk=pk)
    pide_foto, foto = servicios.foto_para_formulario(
        postulacion.documentos.select_related("requisito__tipo_documento", "archivo")
    )
    if pide_foto and foto is None:
        messages.error(request, "Para descargar el formulario, primero tome o cargue su foto 3x4")
        return _a_documentos(pk)
    contenido = formulario_pdf.generar(postulacion, foto)
    _auditar(request, "formulario.descargar", postulacion, {}, {})
    respuesta = HttpResponse(contenido, content_type="application/pdf")
    nombre = f"formulario-foest-{postulacion.convocatoria.periodo}.pdf"
    respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
    respuesta["Cache-Control"] = "private, no-store"
    return respuesta
