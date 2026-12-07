"""Panel del gestor documental: bandeja, visor de documentos, revisión y cálculo."""

from pathlib import PurePath

from django.contrib import messages
from django.db.models import Count, Q
from django.http import FileResponse, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET, require_POST

from apps.nucleo.estados import TransicionNoPermitida
from apps.nucleo.models import RegistroAuditoria
from apps.postulaciones import calculos, servicios
from apps.postulaciones.estados import maquina_postulacion
from apps.postulaciones.models import (
    Archivo,
    BeneficioSolicitado,
    DocumentoRequerido,
    EstadoDocumento,
    EstadoPostulacion,
    Postulacion,
)

from .formularios import CalculoForm, RadicadoForm, RevisionForm, TramiteForm
from .permisos import gestor_requerido

P = EstadoPostulacion
EN_BANDEJA = (P.PRESENTADA, P.EN_REVISION, P.SUBSANACION, P.CASO_JUNTA, P.CASO_DNP)


def _ip(request: HttpRequest) -> str | None:
    return request.META.get("REMOTE_ADDR")


@gestor_requerido
@require_GET
def bandeja(request: HttpRequest) -> HttpResponse:
    estado = request.GET.get("estado", "")
    buscar = request.GET.get("q", "").strip()
    postulaciones = (
        Postulacion.objects.select_related("persona", "convocatoria")
        .annotate(
            por_revisar=Count(
                "documentos", filter=Q(documentos__estado=EstadoDocumento.EN_REVISION)
            )
        )
        .order_by("fecha_presentacion")
    )
    if estado in P.values:
        postulaciones = postulaciones.filter(estado=estado)
    else:
        postulaciones = postulaciones.filter(estado__in=EN_BANDEJA)
    if buscar:
        postulaciones = postulaciones.filter(
            Q(persona__numero_documento__icontains=buscar)
            | Q(persona__apellidos__icontains=buscar)
            | Q(numero_radicado__icontains=buscar)
        )
    return render(
        request,
        "gestor/bandeja.html",
        {
            "postulaciones": postulaciones[:200],
            "estados": P.choices,
            "estado": estado,
            "q": buscar,
        },
    )


@gestor_requerido
@require_GET
def postulacion(request: HttpRequest, pk) -> HttpResponse:
    postulacion = get_object_or_404(
        Postulacion.objects.select_related("persona", "convocatoria", "regimen"), pk=pk
    )
    documentos = list(
        postulacion.documentos.select_related("requisito__tipo_documento", "archivo").order_by(
            "requisito__tipo_documento__nombre"
        )
    )
    elegido = None
    if request.GET.get("documento"):
        elegido = next((d for d in documentos if str(d.pk) == request.GET["documento"]), None)
    elif documentos:
        elegido = next((d for d in documentos if d.archivo_id), documentos[0])
    versiones = []
    if elegido is not None:
        versiones = Archivo.objects.filter(
            persona=postulacion.persona, tipo_documento=elegido.requisito.tipo_documento
        )
    beneficios = [
        (b, CalculoForm(instance=b, prefix=str(b.pk)))
        for b in postulacion.beneficios.select_related("regla", "destino")
    ]
    return render(
        request,
        "gestor/postulacion.html",
        {
            "postulacion": postulacion,
            "documentos": documentos,
            "elegido": elegido,
            "versiones": versiones,
            "revisiones": elegido.revisiones.select_related("revisor")[:10] if elegido else [],
            "revision_form": RevisionForm(),
            "radicado_form": RadicadoForm(
                initial={
                    "numero_radicado": postulacion.numero_radicado,
                    "fecha_radicado": postulacion.fecha_radicado,
                    "numero_carpeta": postulacion.numero_carpeta,
                }
            ),
            "destinos": [
                (valor, P(valor).label)
                for valor in maquina_postulacion.destinos_permitidos(postulacion, request.user)
            ],
            "beneficios": beneficios,
            "tramite_form": TramiteForm(
                initial={"tramite": postulacion.tramite, "regimen": postulacion.regimen_id}
            ),
            "puede_corregir_tramite": postulacion.estado not in servicios.ESTADOS_CERRADOS,
        },
    )


@gestor_requerido
@require_GET
@xframe_options_sameorigin
def ver_archivo(request: HttpRequest, pk) -> HttpResponse:
    """Muestra el archivo dentro del navegador (vista previa), sin forzar la descarga.

    El archivo pasa por el servidor: así se comprueba el permiso y cada vista queda en la
    auditoría, y el bucket nunca se expone al navegador.
    """
    archivo = get_object_or_404(Archivo, pk=pk)
    RegistroAuditoria.objects.create(
        usuario=request.user,
        accion="archivo.ver",
        objeto_tipo="postulaciones.Archivo",
        objeto_id=str(archivo.pk),
        ip=_ip(request),
    )
    nombre = (
        f"{archivo.tipo_documento.codigo}-v{archivo.version}{PurePath(archivo.archivo.name).suffix}"
    )
    respuesta = FileResponse(
        archivo.archivo.open("rb"), content_type=archivo.tipo_mime, filename=nombre
    )
    respuesta["Content-Disposition"] = f'inline; filename="{nombre}"'
    respuesta["Cache-Control"] = "private, no-store"
    respuesta["X-Content-Type-Options"] = "nosniff"
    return respuesta


@gestor_requerido
@require_GET
def version_documento(request: HttpRequest, pk) -> JsonResponse:
    """Versión vigente del documento. El visor la consulta para avisar de cambios."""
    documento = get_object_or_404(DocumentoRequerido, pk=pk)
    return JsonResponse(
        {
            "archivo": str(documento.archivo_id) if documento.archivo_id else None,
            "estado": documento.estado,
            "estado_texto": documento.get_estado_display(),
        }
    )


def _volver(postulacion_id, documento_id=None) -> HttpResponse:
    url = reverse("gestor:postulacion", args=[postulacion_id])
    return redirect(f"{url}?documento={documento_id}" if documento_id else url)


@gestor_requerido
@require_POST
def revisar(request: HttpRequest, pk) -> HttpResponse:
    documento = get_object_or_404(DocumentoRequerido, pk=pk)
    form = RevisionForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Elija el resultado de la revisión")
        return _volver(documento.postulacion_id, documento.pk)
    archivo_visto = request.POST.get("archivo_visto")
    if archivo_visto != (str(documento.archivo_id) if documento.archivo_id else ""):
        messages.warning(
            request,
            "El estudiante subió otra versión mientras usted revisaba. Revise la nueva.",
        )
        return _volver(documento.postulacion_id, documento.pk)
    try:
        servicios.revisar_documento(
            documento, form.cleaned_data["estado"], request.user, form.cleaned_data["comentario"]
        )
    except (TransicionNoPermitida, servicios.ReglaIncumplida) as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Revisión guardada")
    return _volver(documento.postulacion_id, documento.pk)


@gestor_requerido
@require_POST
def cambiar_estado(request: HttpRequest, pk) -> HttpResponse:
    postulacion = get_object_or_404(Postulacion, pk=pk)
    try:
        maquina_postulacion.transicionar(
            postulacion,
            request.POST.get("destino", ""),
            request.user,
            comentario=request.POST.get("comentario", ""),
            ip=_ip(request),
        )
    except TransicionNoPermitida as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Estado actualizado")
    return _volver(postulacion.pk)


@gestor_requerido
@require_POST
def radicado(request: HttpRequest, pk) -> HttpResponse:
    postulacion = get_object_or_404(Postulacion, pk=pk)
    form = RadicadoForm(request.POST)
    if form.is_valid():
        try:
            servicios.registrar_radicado(
                postulacion,
                form.cleaned_data["numero_radicado"],
                form.cleaned_data["fecha_radicado"],
                request.user,
                form.cleaned_data["numero_carpeta"],
            )
        except (TransicionNoPermitida, servicios.ReglaIncumplida) as error:
            messages.error(request, str(error))
        else:
            messages.success(request, "Radicado registrado")
    else:
        messages.error(request, "Revise el número y la fecha del radicado")
    return _volver(postulacion.pk)


@gestor_requerido
@require_POST
def corregir_tramite(request: HttpRequest, pk) -> HttpResponse:
    postulacion = get_object_or_404(Postulacion, pk=pk)
    form = TramiteForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Elija trámite y régimen y escriba el motivo")
        return _volver(postulacion.pk)
    try:
        servicios.corregir_tramite(
            postulacion,
            form.cleaned_data["tramite"],
            form.cleaned_data["regimen"],
            form.cleaned_data["motivo"],
            request.user,
            ip=_ip(request),
        )
    except (TransicionNoPermitida, servicios.ReglaIncumplida) as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Trámite corregido; la lista de documentos se recalculó")
    return _volver(postulacion.pk)


@gestor_requerido
@require_POST
def calcular(request: HttpRequest, pk) -> HttpResponse:
    beneficio = get_object_or_404(
        BeneficioSolicitado.objects.select_related("postulacion__convocatoria"), pk=pk
    )
    form = CalculoForm(request.POST, instance=beneficio, prefix=str(beneficio.pk))
    if not form.is_valid():
        messages.error(request, "Revise los datos del cálculo: " + form.errors.as_text())
        return _volver(beneficio.postulacion_id)
    beneficio = form.save()
    try:
        calculos.calcular_beneficio(beneficio)
    except calculos.CalculoImposible as error:
        messages.error(request, f"{beneficio.get_tipo_display()}: {error}")
    else:
        messages.success(request, f"{beneficio.get_tipo_display()}: valor calculado")
    return _volver(beneficio.postulacion_id)
