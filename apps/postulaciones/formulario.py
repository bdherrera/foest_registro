"""Formulario de solicitud GE-F041 diligenciado en línea.

Reúne los datos del formulario, los precarga con la postulación anterior de la persona,
mantiene los beneficios y la checklist al día y dice qué falta antes de enviar.
"""

from __future__ import annotations

from decimal import Decimal

from django.db import transaction

from apps.catalogos.models import DestinoTransporte, Municipio
from apps.convocatorias.models import TipoBeneficio, Tramite

from .importador import normalizar
from .models import (
    DECLARACIONES,
    INCENTIVOS_ESPECIALES,
    BeneficioSolicitado,
    DatosAcademicos,
    EstadoPostulacion,
    FormularioSolicitud,
    Postulacion,
)

# No se copian de un semestre a otro: cambian cada vez o deben confirmarse de nuevo.
NO_SE_PRECARGAN = {
    "id",
    "postulacion",
    "creado_en",
    "actualizado_en",
    "declaraciones",
    "valor_matricula",
    "autoriza_datos_sensibles",
}
OTROS_SUBSIDIOS = [
    (TipoBeneficio.TRANSPORTE, "Subsidio de transporte (ST)"),
    (TipoBeneficio.SOSTENIMIENTO, "Apoyo de sostenimiento (AS)"),
    (TipoBeneficio.MOVILIDAD, "Apoyo a la movilidad nacional e internacional (AM)"),
    (TipoBeneficio.INVESTIGACION, "Apoyo a la investigación (AI)"),
]
CON_GIRO = (TipoBeneficio.TRANSPORTE, TipoBeneficio.SOSTENIMIENTO, TipoBeneficio.MOVILIDAD)


def _anterior(postulacion: Postulacion) -> Postulacion | None:
    return (
        Postulacion.objects.filter(persona=postulacion.persona)
        .exclude(pk=postulacion.pk)
        .order_by("-convocatoria__periodo", "-creado_en")
        .first()
    )


@transaction.atomic
def obtener(postulacion: Postulacion) -> FormularioSolicitud:
    """El formulario de la postulación; la primera vez se precarga con el anterior."""
    existente = FormularioSolicitud.objects.filter(postulacion=postulacion).first()
    if existente:
        return existente
    formulario = FormularioSolicitud(postulacion=postulacion)
    anterior = _anterior(postulacion)
    previo = FormularioSolicitud.objects.filter(postulacion=anterior).first() if anterior else None
    if previo:
        for campo in FormularioSolicitud._meta.concrete_fields:
            if campo.name not in NO_SE_PRECARGAN:
                setattr(formulario, campo.attname, getattr(previo, campo.attname))
    formulario.save()
    _precargar_academicos(postulacion, anterior)
    return formulario


def _precargar_academicos(postulacion: Postulacion, anterior: Postulacion | None) -> None:
    if anterior is None or DatosAcademicos.objects.filter(postulacion=postulacion).exists():
        return
    previos = DatosAcademicos.objects.filter(postulacion=anterior).first()
    if previos is None:
        return
    DatosAcademicos.objects.create(
        postulacion=postulacion,
        programa=previos.programa,
        institucion_texto=previos.institucion_texto,
        programa_texto=previos.programa_texto,
        semestre=min(previos.semestre + 1, 12),
        ciudad=previos.ciudad,
        sede=previos.sede,
        nivel=previos.nivel,
        modalidad=previos.modalidad,
        horario=previos.horario,
        snies=previos.snies,
    )


def modalidad_actual(postulacion: Postulacion) -> str:
    beneficio = postulacion.beneficios.exclude(modalidad="").first()
    return beneficio.modalidad if beneficio else ""


@transaction.atomic
def guardar_beneficios(postulacion: Postulacion, modalidad: str, otros: list[str]) -> None:
    """Deja los beneficios iguales a lo marcado y recalcula la checklist."""
    from .servicios import generar_checklist

    deseados: dict[str, str] = {}
    if modalidad:
        tipo = (
            TipoBeneficio.INCENTIVO
            if modalidad in INCENTIVOS_ESPECIALES
            else TipoBeneficio.MATRICULA
        )
        deseados[tipo] = modalidad
    for tipo in otros:
        deseados.setdefault(tipo, "")
    postulacion.beneficios.exclude(tipo__in=deseados).delete()
    for tipo, mod in deseados.items():
        BeneficioSolicitado.objects.update_or_create(
            postulacion=postulacion, tipo=tipo, defaults={"modalidad": mod}
        )
    sincronizar_calculo(postulacion)
    generar_checklist(postulacion)


def destinos_vigentes(periodo: str):
    """La tarifa más reciente de cada destino, vigente para el periodo."""
    vistos, ids = set(), []
    for d in DestinoTransporte.objects.filter(vigente_desde__lte=periodo).order_by(
        "nombre", "-vigente_desde"
    ):
        if d.nombre not in vistos:
            vistos.add(d.nombre)
            ids.append(d.pk)
    return DestinoTransporte.objects.filter(pk__in=ids).order_by("nombre")


def tarifa_para(municipio: Municipio | None, periodo: str) -> DestinoTransporte | None:
    """Tarifa de transporte del municipio, si FOEST la tiene registrada para el periodo."""
    if municipio is None:
        return None
    # "Bogotá, D.C." también coincide con una tarifa llamada "Bogotá".
    buscados = {
        normalizar(municipio.nombre),
        normalizar(str(municipio)),
        normalizar(municipio.nombre.split(",")[0]),
    }
    for tarifa in destinos_vigentes(periodo):
        if normalizar(tarifa.nombre) in buscados:
            return tarifa
    return None


def sincronizar_calculo(postulacion: Postulacion) -> None:
    """Pasa al beneficio los datos declarados que usa el cálculo (matrícula, días, destino)."""
    formulario = FormularioSolicitud.objects.filter(postulacion=postulacion).first()
    if formulario is None:
        return
    postulacion.beneficios.filter(
        tipo__in=(TipoBeneficio.MATRICULA, TipoBeneficio.INCENTIVO)
    ).update(valor_matricula=formulario.valor_matricula)
    tarifa = tarifa_para(formulario.ciudad_destino, postulacion.convocatoria.periodo)
    if formulario.destino_id != (tarifa.pk if tarifa else None):
        formulario.destino = tarifa
        formulario.save(update_fields=["destino"])
    postulacion.beneficios.filter(tipo=TipoBeneficio.TRANSPORTE).update(
        destino=tarifa, dias_semana=len(formulario.dias_clase) or None
    )


def _mayuscula_inicial(texto: str) -> str:
    """'¿trabaja actualmente?' -> '¿Trabaja actualmente?'; respeta siglas como EPS."""
    for i, letra in enumerate(texto):
        if letra.isalpha():
            return texto[:i] + letra.upper() + texto[i + 1 :]
    return texto


def _vacio(valor) -> bool:
    return valor is None or valor == "" or valor == []


def faltantes(postulacion: Postulacion) -> list[str]:
    """Lo que falta en el formulario para poder enviar. Lista vacía = completo."""
    formulario = FormularioSolicitud.objects.filter(postulacion=postulacion).first()
    academicos = DatosAcademicos.objects.filter(postulacion=postulacion).first()
    if formulario is None:
        return ["Diligencie el formulario de solicitud"]
    tipos = set(postulacion.beneficios.values_list("tipo", flat=True))
    falta: list[str] = []

    def exigir(objeto, campos: list[str]) -> None:
        for campo in campos:
            if objeto is None or _vacio(getattr(objeto, campo)):
                modelo = (objeto or DatosAcademicos)._meta
                falta.append(_mayuscula_inicial(str(modelo.get_field(campo).verbose_name)))

    exigir(
        formulario,
        [
            "lugar_expedicion",
            "estado_civil",
            "eps",
            "afiliacion_eps",
            "trabaja",
            "vivienda",
            "estrato",
            "personas_hogar",
        ],
    )
    if not (formulario.emergencia_nombre and formulario.emergencia_telefono):
        falta.append("Contacto familiar de emergencia")
    if formulario.trabaja:
        exigir(formulario, ["sector_laboral", "empresa"])
    if formulario.grupos_poblacionales and not formulario.autoriza_datos_sensibles:
        falta.append("Autorización para tratar los datos de grupo poblacional")
    if not tipos:
        falta.append("Elija al menos un beneficio")
    elif not modalidad_actual(postulacion) and tipos & {
        TipoBeneficio.MATRICULA,
        TipoBeneficio.INCENTIVO,
    }:
        falta.append("Elija el incentivo especial o la línea de formación")
    if academicos is None:
        falta.append("Datos del programa de educación superior")
    else:
        if not academicos.programa_id:
            falta.append("Institución y programa de la lista del SNIES")
        exigir(academicos, ["ciudad", "nivel", "modalidad", "horario"])
        if postulacion.tramite != Tramite.PRIMERA_VEZ:
            exigir(academicos, ["promedio", "materias_inscritas", "continua_mismo_programa"])
    if postulacion.tramite == Tramite.PRIMERA_VEZ:
        exigir(formulario, ["colegio", "icfes_puntaje", "icfes_anio"])
    if tipos & {TipoBeneficio.MATRICULA, TipoBeneficio.INCENTIVO}:
        exigir(formulario, ["valor_matricula"])
    if TipoBeneficio.TRANSPORTE in tipos:
        exigir(formulario, ["dias_clase", "ciudad_destino"])
    if tipos & set(CON_GIRO):
        exigir(formulario, ["nequi"])
    if len([d for d in formulario.declaraciones if d]) < len(DECLARACIONES):
        falta.append("Marque las 6 declaraciones")
    return falta


def editable(postulacion: Postulacion) -> bool:
    return postulacion.estado == EstadoPostulacion.BORRADOR


# --- Valor en letras (el GE-F041 lo pide junto al número) ------------------------------------

UNIDADES = (
    "cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince "
    "dieciséis diecisiete dieciocho diecinueve veinte veintiuno veintidós veintitrés "
    "veinticuatro veinticinco veintiséis veintisiete veintiocho veintinueve"
).split()
DECENAS = "_ _ _ treinta cuarenta cincuenta sesenta setenta ochenta noventa".split()
CENTENAS = (
    "_ ciento doscientos trescientos cuatrocientos quinientos seiscientos setecientos "
    "ochocientos novecientos"
).split()


def _menor_mil(n: int) -> str:
    if n == 100:
        return "cien"
    partes = []
    if n >= 100:
        partes.append(CENTENAS[n // 100])
        n %= 100
    if n >= 30:
        decena = DECENAS[n // 10]
        partes.append(f"{decena} y {UNIDADES[n % 10]}" if n % 10 else decena)
    elif n or not partes:
        partes.append(UNIDADES[n])
    return " ".join(partes)


def _apocopar(texto: str) -> str:
    """'veintiuno mil' -> 'veintiún mil'; 'uno millones' -> 'un millones'."""
    if texto.endswith("veintiuno"):
        return texto[:-1].replace("veintiun", "veintiún")
    if texto.endswith("uno"):
        return texto[:-1]
    return texto


def en_letras(valor: Decimal | int | None) -> str:
    """1250000 -> 'un millón doscientos cincuenta mil pesos'."""
    if valor is None:
        return ""
    n = int(valor)
    if n == 0:
        return "cero pesos"
    partes = []
    millones, resto = divmod(n, 1_000_000)
    miles, unidades = divmod(resto, 1000)
    if millones:
        partes.append(
            "un millón" if millones == 1 else f"{_apocopar(en_letras_entero(millones))} millones"
        )
    if miles:
        partes.append("mil" if miles == 1 else f"{_apocopar(_menor_mil(miles))} mil")
    if unidades:
        partes.append(_menor_mil(unidades))
    texto = " ".join(partes)
    if unidades == 0 and miles == 0:
        texto += " de"
    return f"{texto} pesos"


def en_letras_entero(n: int) -> str:
    return en_letras(n).removesuffix(" pesos").removesuffix(" de")
