"""Consulta de los documentos que cumplieron: solo lectura, disponible después de la revisión."""

import uuid

from django.core.paginator import Paginator
from django.db.models import Exists, F, OuterRef, Prefetch, Q, QuerySet
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.convocatorias.models import Convocatoria, TipoDocumento
from apps.postulaciones.models import (
    DocumentoRequerido,
    EstadoDocumento,
    EstadoPostulacion,
    Postulacion,
)

from .permisos import gestor_requerido

POR_PAGINA = 20


def documentos_cumplidos() -> QuerySet[DocumentoRequerido]:
    """Documentos con archivo marcados Cumple.

    También los reutilizados de una postulación que cumplió: son copias ya aprobadas en una
    postulación anterior y el motor de estados las acepta sin marcarlas de nuevo.
    """
    return DocumentoRequerido.objects.filter(
        Q(estado=EstadoDocumento.CUMPLE)
        | Q(estado=EstadoDocumento.REUTILIZADO, postulacion__estado=EstadoPostulacion.CUMPLE),
        archivo__isnull=False,
    )


def _elegido(valor: str) -> DocumentoRequerido | None:
    try:
        pk = uuid.UUID(valor)
    except ValueError:
        return None
    return (
        documentos_cumplidos()
        .select_related("requisito__tipo_documento", "archivo", "postulacion__persona")
        .filter(pk=pk)
        .first()
    )


@gestor_requerido
@require_GET
def documentos(request: HttpRequest) -> HttpResponse:
    filtros = {
        "q": request.GET.get("q", "").strip(),
        "periodo": request.GET.get("periodo", ""),
        "tipo": request.GET.get("tipo", ""),
        "solo_cumplen": request.GET.get("postulacion") == EstadoPostulacion.CUMPLE,
    }
    cumplidos = documentos_cumplidos()
    if filtros["tipo"]:
        cumplidos = cumplidos.filter(requisito__tipo_documento__codigo=filtros["tipo"])

    postulaciones = Postulacion.objects.filter(
        Exists(cumplidos.filter(postulacion=OuterRef("pk")))
    ).select_related("persona", "convocatoria")
    if filtros["solo_cumplen"]:
        postulaciones = postulaciones.filter(estado=EstadoPostulacion.CUMPLE)
    if filtros["periodo"]:
        postulaciones = postulaciones.filter(convocatoria__periodo=filtros["periodo"])
    # Cada palabra debe aparecer en algún dato: así sirve buscar "Ana Prueba".
    for palabra in filtros["q"].split():
        postulaciones = postulaciones.filter(
            Q(persona__numero_documento__icontains=palabra)
            | Q(persona__nombres__icontains=palabra)
            | Q(persona__apellidos__icontains=palabra)
            | Q(numero_radicado__icontains=palabra)
        )
    postulaciones = postulaciones.order_by(
        F("fecha_presentacion").desc(nulls_last=True), "pk"
    ).prefetch_related(
        Prefetch(
            "documentos",
            queryset=cumplidos.select_related("requisito__tipo_documento").order_by(
                "requisito__tipo_documento__nombre", "pk"
            ),
            to_attr="cumplidos",
        )
    )
    pagina = Paginator(postulaciones, POR_PAGINA).get_page(request.GET.get("pagina"))

    # Nada se abre hasta que la persona lo elige: cada archivo visto queda en la auditoría.
    elegido = _elegido(request.GET.get("ver", ""))
    anterior = siguiente = aprobacion = None
    if elegido is not None:
        aprobacion = (
            elegido.revisiones.filter(estado=EstadoDocumento.CUMPLE)
            .select_related("revisor")
            .first()
        )
        for postulacion in pagina:
            claves = [d.pk for d in postulacion.cumplidos]
            if elegido.pk in claves:
                lugar = claves.index(elegido.pk)
                anterior = claves[lugar - 1] if lugar else None
                siguiente = claves[lugar + 1] if lugar + 1 < len(claves) else None
    return render(
        request,
        "gestor/documentos.html",
        {
            "pagina": pagina,
            "convocatorias": Convocatoria.objects.order_by("-periodo"),
            "tipos": TipoDocumento.objects.all(),
            "elegido": elegido,
            "aprobacion": aprobacion,
            "anterior": anterior,
            "siguiente": siguiente,
            **filtros,
        },
    )
