"""Formulario de solicitud GE-F041 en el portal del beneficiario."""

from __future__ import annotations

import uuid

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET

from apps.catalogos.models import Institucion, Programa
from apps.convocatorias.models import TipoBeneficio, Tramite
from apps.nucleo.models import RegistroAuditoria
from apps.nucleo.red import ip_cliente

from . import formulario, servicios
from .formularios_solicitud import (
    NIVEL_SNIES,
    BeneficiosForm,
    DeclaracionesForm,
    ProgramaForm,
    SolicitudForm,
)
from .importador import normalizar
from .models import DatosAcademicos
from .opciones import CON_GIRO, OTROS_SUBSIDIOS
from .permisos import persona_requerida
from .vistas_portal import _mi_postulacion

CAMPOS_FASE = {
    "datos": [
        "lugar_expedicion",
        "estado_civil",
        "eps",
        "afiliacion_eps",
        "sisben_categoria",
        "sisben_fecha_encuesta",
        "otros_apoyos",
        "otro_apoyo_cual",
        "grupos_poblacionales",
        "grupo_otro",
        "autoriza_datos_sensibles",
    ],
    "hogar": [
        "trabaja",
        "sector_laboral",
        "empresa",
        "cargo",
        "vivienda",
        "tiempo_vivienda",
        "estrato",
        "personas_a_cargo",
        "personas_hogar",
        "emergencia_nombre",
        "emergencia_parentesco",
        "emergencia_telefono",
        "emergencia_cedula",
        "emergencia_ocupacion",
        "emergencia_correo",
        "emergencia_direccion",
    ],
    "estudios": [
        "colegio",
        "fecha_grado",
        "icfes_puntaje",
        "icfes_anio",
        "promedio_once",
        "puesto_once",
    ],
}


def _campos_valores(tipos: set[str]) -> list[str]:
    campos = []
    if tipos & {TipoBeneficio.MATRICULA, TipoBeneficio.INCENTIVO}:
        campos.append("valor_matricula")
    if TipoBeneficio.TRANSPORTE in tipos:
        campos += ["dias_clase", "municipio_destino"]
    if tipos & set(CON_GIRO):
        campos.append("nequi")
    return campos


def _fase_inicial(fases, falta) -> str:
    return next((c for c, _ in fases if falta[c]), fases[0][0])


@persona_requerida
def solicitud(request: HttpRequest, pk) -> HttpResponse:
    postulacion = _mi_postulacion(request, pk)
    editable = formulario.editable(postulacion)
    datos = formulario.obtener(postulacion)
    fases = formulario.fases_que_aplican(postulacion)
    claves = [c for c, _ in fases]
    falta = formulario.faltantes_por_fase(postulacion)
    fase = request.GET.get("fase") or _fase_inicial(fases, falta)
    if fase not in claves:
        return redirect(f"{reverse('portal:solicitud', args=[pk])}?fase={claves[0]}")
    indice = claves.index(fase)
    tipos = set(postulacion.beneficios.values_list("tipo", flat=True))
    academicos = DatosAcademicos.objects.filter(postulacion=postulacion).first()
    es_primera_vez = postulacion.tramite == Tramite.PRIMERA_VEZ

    campos = _campos_valores(tipos) if fase == "valores" else CAMPOS_FASE.get(fase, [])
    if fase == "estudios" and not es_primera_vez:
        campos = []
    usa = {
        "solicitud": bool(campos),
        "programa": fase == "estudios",
        "beneficios": fase == "beneficios",
        "declaraciones": fase == "declaraciones",
    }
    periodo = postulacion.convocatoria.periodo
    envio = request.POST if request.method == "POST" and editable else None
    solicitud_form = SolicitudForm(envio, instance=datos, periodo=periodo, campos=campos)
    programa_form = ProgramaForm(envio, instance=academicos, prefix="prog")
    beneficios_form = BeneficiosForm(
        envio,
        prefix="ben",
        initial={
            "modalidad": formulario.modalidad_actual(postulacion),
            "otros": [t for t in tipos if t in dict(OTROS_SUBSIDIOS)],
        },
    )
    declaraciones_form = DeclaracionesForm(
        envio,
        prefix="dec",
        initial={f"d{i}": bool(v) for i, v in enumerate(datos.declaraciones, start=1)},
    )
    formularios = {
        "solicitud": solicitud_form,
        "programa": programa_form,
        "beneficios": beneficios_form,
        "declaraciones": declaraciones_form,
    }
    if envio is not None:
        activos = [formularios[k] for k, v in usa.items() if v]
        if all(f.is_valid() for f in activos):
            with transaction.atomic():
                # Si la postulación se envió desde otra pestaña, este guardado ya no se aplica.
                try:
                    servicios.exigir_borrador(postulacion)
                except servicios.ReglaIncumplida as error:
                    messages.error(request, str(error))
                    return redirect("portal:postulacion", pk=postulacion.pk)
                if usa["solicitud"] or usa["declaraciones"]:
                    datos = solicitud_form.save(commit=False) if usa["solicitud"] else datos
                    if usa["declaraciones"]:
                        datos.declaraciones = declaraciones_form.como_lista()
                    datos.save()
                if usa["programa"]:
                    academicos = programa_form.save(commit=False)
                    academicos.postulacion = postulacion
                    academicos.save()
                if usa["beneficios"]:
                    formulario.guardar_beneficios(
                        postulacion,
                        beneficios_form.cleaned_data["modalidad"],
                        beneficios_form.cleaned_data["otros"],
                    )
                else:
                    formulario.sincronizar_calculo(postulacion)
                RegistroAuditoria.objects.create(
                    usuario=request.user,
                    accion="formulario.guardar",
                    objeto_tipo="postulaciones.Postulacion",
                    objeto_id=str(postulacion.pk),
                    despues={"fase": fase},
                    ip=ip_cliente(request),
                )
            return _despues_de_guardar(request, postulacion, fase)
        messages.error(request, "Revise los campos marcados. No se guardó esta parte.")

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
            "es_primera_vez": es_primera_vez,
            "fase": fase,
            "fase_nombre": fases[indice][1],
            "numero_fase": indice + 1,
            "total_fases": len(fases),
            "anterior": claves[indice - 1] if indice else None,
            "siguiente": claves[indice + 1] if indice + 1 < len(claves) else None,
            "fases": [
                {"clave": c, "nombre": n, "completa": not falta[c], "actual": c == fase}
                for c, n in fases
            ],
            "falta_fase": falta[fase],
            "faltantes": formulario.faltantes(postulacion),
            "campos_valores": campos if fase == "valores" else [],
            "valor_en_letras": formulario.en_letras(datos.valor_matricula),
            "contacto": request.persona.contactos.order_by("-actualizado_en").first(),
        },
    )


def _despues_de_guardar(request: HttpRequest, postulacion, fase: str) -> HttpResponse:
    """Pasa a la siguiente fase; al final, a la postulación si ya no falta nada."""
    url = reverse("portal:solicitud", args=[postulacion.pk])
    claves = [c for c, _ in formulario.fases_que_aplican(postulacion)]
    if request.POST.get("accion") == "salir":
        messages.success(request, "Guardado. Puede seguir más tarde.")
        return redirect("portal:postulacion", pk=postulacion.pk)
    if fase in claves and claves.index(fase) + 1 < len(claves):
        return redirect(f"{url}?fase={claves[claves.index(fase) + 1]}")
    falta = formulario.faltantes_por_fase(postulacion)
    pendiente = next((c for c in claves if falta[c]), None)
    if pendiente:
        messages.error(request, "Guardado, pero aún faltan datos en la fase marcada.")
        return redirect(f"{url}?fase={pendiente}")
    messages.success(request, "Formulario completo. Ahora cargue los documentos.")
    return redirect("portal:postulacion", pk=postulacion.pk)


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
