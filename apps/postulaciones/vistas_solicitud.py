"""Formulario de solicitud GE-F041 en el portal del beneficiario."""

from __future__ import annotations

import uuid

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from apps.catalogos.models import Institucion, Programa
from apps.convocatorias.models import Tramite
from apps.nucleo.models import RegistroAuditoria

from . import formulario
from .formularios_solicitud import (
    NIVEL_SNIES,
    BeneficiosForm,
    DeclaracionesForm,
    ProgramaForm,
    SolicitudForm,
)
from .importador import normalizar
from .models import DatosAcademicos
from .permisos import persona_requerida
from .vistas_portal import _mi_postulacion

SECCIONES = [
    ("estudiante", "1. Datos del estudiante"),
    ("hogar", "Trabajo, hogar y contacto de emergencia"),
    ("beneficios", "2. Beneficios que solicita"),
    ("bachillerato", "Educación media (bachillerato)"),
    ("programa", "Programa de educación superior"),
    ("matricula", "Valor de la matrícula"),
    ("transporte", "Subsidio de transporte y giro"),
    ("declaraciones", "3. Declaraciones"),
]


@persona_requerida
def solicitud(request: HttpRequest, pk) -> HttpResponse:
    postulacion = _mi_postulacion(request, pk)
    editable = formulario.editable(postulacion)
    datos = formulario.obtener(postulacion)
    academicos = DatosAcademicos.objects.filter(postulacion=postulacion).first()
    periodo = postulacion.convocatoria.periodo
    inicial_beneficios = {
        "modalidad": formulario.modalidad_actual(postulacion),
        "otros": list(
            postulacion.beneficios.filter(
                tipo__in=[t for t, _ in formulario.OTROS_SUBSIDIOS]
            ).values_list("tipo", flat=True)
        ),
    }
    inicial_declaraciones = {f"d{i}": bool(v) for i, v in enumerate(datos.declaraciones, start=1)}
    if request.method == "POST" and editable:
        solicitud_form = SolicitudForm(request.POST, instance=datos, periodo=periodo)
        programa_form = ProgramaForm(request.POST, instance=academicos, prefix="prog")
        beneficios_form = BeneficiosForm(request.POST, prefix="ben")
        declaraciones_form = DeclaracionesForm(request.POST, prefix="dec")
        formularios = [solicitud_form, programa_form, beneficios_form, declaraciones_form]
        if all(f.is_valid() for f in formularios):
            with transaction.atomic():
                datos = solicitud_form.save(commit=False)
                datos.declaraciones = declaraciones_form.como_lista()
                datos.save()
                academicos = programa_form.save(commit=False)
                academicos.postulacion = postulacion
                academicos.save()
                formulario.guardar_beneficios(
                    postulacion,
                    beneficios_form.cleaned_data["modalidad"],
                    beneficios_form.cleaned_data["otros"],
                )
                RegistroAuditoria.objects.create(
                    usuario=request.user,
                    accion="formulario.guardar",
                    objeto_tipo="postulaciones.Postulacion",
                    objeto_id=str(postulacion.pk),
                    ip=request.META.get("REMOTE_ADDR"),
                )
            falta = formulario.faltantes(postulacion)
            if falta:
                messages.success(request, "Formulario guardado. Puede seguir más tarde.")
                return redirect("portal:solicitud", pk=pk)
            messages.success(request, "Formulario completo. Ahora cargue los documentos.")
            return redirect("portal:postulacion", pk=pk)
        messages.error(request, "Revise los campos marcados. No se guardó nada.")
    else:
        solicitud_form = SolicitudForm(instance=datos, periodo=periodo)
        programa_form = ProgramaForm(instance=academicos, prefix="prog")
        beneficios_form = BeneficiosForm(initial=inicial_beneficios, prefix="ben")
        declaraciones_form = DeclaracionesForm(initial=inicial_declaraciones, prefix="dec")
    return render(
        request,
        "portal/solicitud.html",
        {
            "postulacion": postulacion,
            "editable": editable,
            "f": solicitud_form,
            "programa_form": programa_form,
            "beneficios_form": beneficios_form,
            "declaraciones_form": declaraciones_form,
            "es_primera_vez": postulacion.tramite == Tramite.PRIMERA_VEZ,
            "faltantes": formulario.faltantes(postulacion),
            "valor_en_letras": formulario.en_letras(datos.valor_matricula),
            "contacto": request.persona.contactos.order_by("-actualizado_en").first(),
            "secciones": SECCIONES,
        },
    )


@persona_requerida
@require_GET
def buscar_instituciones(request: HttpRequest) -> JsonResponse:
    """Instituciones con programas activos cuyo nombre contiene todas las palabras escritas."""
    palabras = normalizar((request.GET.get("q") or "").strip()).split()[:5]
    if not palabras or sum(len(p) for p in palabras) < 2:
        return JsonResponse({"resultados": []})
    instituciones = (
        Institucion.objects.filter(programas__activo=True)
        .annotate(total=Count("programas", filter=Q(programas__activo=True)))
        .order_by("nombre_oficial")
    )
    resultados = []
    for institucion in instituciones:
        nombre = normalizar(institucion.nombre_oficial)
        if all(p in nombre for p in palabras):
            resultados.append(
                {
                    "id": str(institucion.pk),
                    "nombre": institucion.nombre_oficial,
                    "programas": institucion.total,
                }
            )
            if len(resultados) == 20:
                break
    return JsonResponse({"resultados": resultados})


def _institucion_pedida(request: HttpRequest) -> Institucion | None:
    valor = request.GET.get("institucion") or ""
    try:
        return Institucion.objects.filter(pk=uuid.UUID(valor)).first()
    except ValueError:
        return None


@persona_requerida
@require_GET
def buscar_programas(request: HttpRequest) -> JsonResponse:
    """Programas activos del SNIES; si llega la institución, solo los de ella."""
    consulta = (request.GET.get("q") or "").strip()
    institucion = _institucion_pedida(request)
    if institucion is None and len(consulta) < 3:
        return JsonResponse({"resultados": []})
    filtro = Q(activo=True)
    if institucion is not None:
        filtro &= Q(institucion=institucion)
    for palabra in normalizar(consulta).split()[:5]:
        filtro &= Q(busqueda__contains=palabra)
    programas = (
        Programa.objects.filter(filtro)
        .select_related("institucion")
        .order_by("nombre", "municipio", "institucion__nombre_oficial")[:60]
    )
    return JsonResponse(
        {
            "resultados": [
                {
                    "id": str(p.pk),
                    "programa": p.nombre,
                    "institucion": p.institucion.nombre_oficial,
                    "institucion_id": str(p.institucion_id),
                    "municipio": p.municipio,
                    "nivel": NIVEL_SNIES.get(p.nivel, ""),
                    "nivel_texto": p.get_nivel_display(),
                    "modalidad": p.modalidad,
                    "snies": p.snies,
                }
                for p in programas
            ]
        }
    )
