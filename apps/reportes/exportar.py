"""Exportación de postulaciones a Excel con el formato de la base de datos oficial de FOEST.

La hoja "BASE DE DATOS" sigue las columnas de la base 2026-2 (título, fila de grupos y
encabezados en la fila 3). Se agregan dos hojas de apoyo: el formulario GE-F041 completo y
el detalle de cada documento revisado.
"""

from __future__ import annotations

import datetime
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO

from django.db.models import Prefetch, QuerySet
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from apps.convocatorias.models import CODIGOS_FOTO, TipoBeneficio
from apps.nucleo.models import Contacto
from apps.postulaciones.models import (
    BeneficioSolicitado,
    DocumentoRequerido,
    EstadoDocumento,
    EstadoPostulacion,
    Postulacion,
    ResultadoBeneficio,
    RevisionDocumento,
)
from apps.postulaciones.opciones import DiaSemana, GrupoPoblacional, OtroApoyo

AZUL = "1F3A93"
AMARILLO = "FFD60A"
BORDE = Border(*(Side(style="thin", color="B8C2E0"),) * 4)

# Columnas de documentos de la base oficial y los códigos de tipo de documento que las llenan.
# Si FOEST crea un tipo con otro código, basta con agregarlo aquí.
CODIGOS_DOCUMENTO = {
    "formulario": ("formulario", "formulario_fisico", "formulario_firmado"),
    "foto": CODIGOS_FOTO,
    "identidad": ("cedula", "documento_identidad", "identidad"),
    "diploma": ("diploma", "diploma_bachiller"),
    "icfes": ("icfes", "saber11", "saber_pro"),
    "sisben": ("sisben",),
    "escolaridad": ("escolaridad", "certificado_escolaridad"),
    "carta": ("carta", "carta_instrucciones"),
    "pagare": ("pagare",),
    "residencia": ("residencia", "certificado_residencia"),
    "horario": ("horario",),
    "cuenta": ("cuenta", "certificado_bancario"),
}
TEXTO_DOCUMENTO = {
    EstadoDocumento.CUMPLE: "CUMPLE",
    EstadoDocumento.REUTILIZADO: "CUMPLE",
    EstadoDocumento.NO_CUMPLE: "NO CUMPLE",
    EstadoDocumento.SUBSANABLE: "SUBSANACIÓN",
    EstadoDocumento.EN_REVISION: "PENDIENTE",
    EstadoDocumento.PENDIENTE: "PENDIENTE",
}
TEXTO_BENEFICIO = {
    TipoBeneficio.TRANSPORTE: "SUBSIDIO DE TRANSPORTE",
    TipoBeneficio.SOSTENIMIENTO: "APOYO DE SOSTENIMIENTO",
    TipoBeneficio.MOVILIDAD: "APOYO A LA MOVILIDAD NACIONAL E INTERNACIONAL",
    TipoBeneficio.INVESTIGACION: "APOYO A LA INVESTIGACIÓN",
}
APOYOS = (TipoBeneficio.SOSTENIMIENTO, TipoBeneficio.MOVILIDAD, TipoBeneficio.INVESTIGACION)
SIN_DATO = "N/A"


def _mayus(texto: object) -> str:
    return str(texto or "").upper()


def _fecha(valor) -> datetime.date | None:
    if isinstance(valor, datetime.datetime):
        return timezone.localtime(valor).date()
    return valor


def _quien(usuario) -> str:
    return str(usuario)


def _numero(valor: Decimal | None) -> float | None:
    return float(valor) if valor is not None else None


@dataclass
class Fila:
    """Datos de una postulación ya cargados, para no consultar la base por cada celda."""

    numero: int
    p: Postulacion

    def __post_init__(self) -> None:
        p = self.p
        self.persona = p.persona
        self.contacto = p.contacto or next(iter(self.persona.contactos.all()), None)
        self.academicos = getattr(p, "datos_academicos", None)
        self.formulario = getattr(p, "formulario", None)
        self.beneficios = {b.tipo: b for b in p.beneficios.all()}
        self.documentos = list(p.documentos.all())
        self.por_codigo = {d.requisito.tipo_documento.codigo: d for d in self.documentos}

    # --- Ayudas ---------------------------------------------------------------------------

    def contacto_dato(self, campo: str) -> str:
        return getattr(self.contacto, campo, "") if self.contacto else ""

    def documento(self, clave: str) -> str:
        for codigo in CODIGOS_DOCUMENTO[clave]:
            if codigo in self.por_codigo:
                return TEXTO_DOCUMENTO.get(self.por_codigo[codigo].estado, "")
        return SIN_DATO

    @property
    def principal(self) -> BeneficioSolicitado | None:
        """El beneficio de matrícula o incentivo, si lo pidió."""
        return self.beneficios.get(TipoBeneficio.MATRICULA) or self.beneficios.get(
            TipoBeneficio.INCENTIVO
        )

    @property
    def transporte(self) -> BeneficioSolicitado | None:
        return self.beneficios.get(TipoBeneficio.TRANSPORTE)

    def valor(self, beneficio: BeneficioSolicitado | None) -> float | None:
        if beneficio is None:
            return None
        return _numero(
            beneficio.valor_aprobado
            if beneficio.valor_aprobado is not None
            else beneficio.valor_calculado
        )

    def resultado(self, beneficios: Iterable[BeneficioSolicitado | None]) -> str:
        beneficios = [b for b in beneficios if b is not None]
        if not beneficios:
            return ""
        estado = self.p.estado
        if estado == EstadoPostulacion.RENUNCIA:
            return "RENUNCIA AL BENEFICIO"
        if estado in (EstadoPostulacion.CASO_JUNTA, EstadoPostulacion.CASO_DNP):
            return _mayus(self.p.get_estado_display())
        if estado == EstadoPostulacion.NO_CUMPLE:
            return "NO APROBADO"
        resultados = {b.resultado for b in beneficios}
        if ResultadoBeneficio.APROBADO in resultados:
            return "APROBADO"
        if resultados == {ResultadoBeneficio.NO_APROBADO}:
            return "NO APROBADO"
        return "PENDIENTE"

    def observaciones(self) -> list[str]:
        notas = [
            f"{d.requisito.tipo_documento.nombre.upper()}: {d.observacion}"
            for d in self.documentos
            if d.observacion and d.estado in (EstadoDocumento.NO_CUMPLE, EstadoDocumento.SUBSANABLE)
        ]
        return notas

    def revisor(self) -> str:
        revisiones = [r for d in self.documentos for r in d.revisiones.all()]
        if not revisiones:
            return ""
        ultima = max(revisiones, key=lambda r: r.creado_en)
        return _quien(ultima.revisor)

    def edad(self) -> int | None:
        nacimiento = self.persona.fecha_nacimiento
        if not nacimiento:
            return None
        referencia = _fecha(self.p.fecha_presentacion) or timezone.localdate()
        cumplio = (referencia.month, referencia.day) >= (nacimiento.month, nacimiento.day)
        return referencia.year - nacimiento.year - (0 if cumplio else 1)

    def estado_materias(self) -> str:
        a = self.academicos
        if a is None or a.materias_inscritas is None:
            return ""
        perdidas = a.materias_perdidas or 0
        if perdidas == 0:
            return "TODAS APROBADAS"
        return f"PERDIÓ {perdidas} MATERIA{'S' if perdidas > 1 else ''}"

    def porcentaje(self) -> object:
        b = self.principal
        if b is None:
            return "TRANSPORTE" if self.transporte else None
        if b.modalidad == "ea":
            return "E.A."
        return float(b.porcentaje) / 100 if b.porcentaje is not None else None


def _institucion(f: Fila):
    a = f.academicos
    if a is None:
        return ""
    return _mayus(a.programa.institucion.nombre_oficial if a.programa_id else a.institucion_texto)


def _programa(f: Fila):
    a = f.academicos
    if a is None:
        return ""
    return _mayus(a.programa.nombre if a.programa_id else a.programa_texto)


def _nivel(f: Fila):
    a = f.academicos
    if a is not None and a.programa_id:
        return _mayus(a.programa.get_nivel_display())
    return _mayus(a.get_nivel_display()) if a and a.nivel else ""


def _grupo_poblacional(f: Fila):
    fo = f.formulario
    if fo is None or not fo.grupos_poblacionales:
        return ""
    if GrupoPoblacional.NO_RESPONDE in fo.grupos_poblacionales:
        return "NO RESPONDE"
    if not GrupoPoblacional.sensibles(fo.grupos_poblacionales):
        return "NINGUNO"
    if not fo.autoriza_datos_sensibles:
        return ""
    nombres = dict(GrupoPoblacional.choices)
    grupos = [nombres.get(g, g) for g in fo.grupos_poblacionales if g != "otro"]
    if "otro" in fo.grupos_poblacionales and fo.grupo_otro:
        grupos.append(fo.grupo_otro)
    return _mayus(", ".join(grupos))


def _sisben(f: Fila, parte: str):
    categoria = _mayus(f.formulario.sisben_categoria if f.formulario else "")
    if not categoria:
        return ""
    return categoria[:1] if parte == "grupo" else categoria


def _apoyos(f: Fila):
    valores = [f.valor(f.beneficios.get(t)) for t in APOYOS]
    valores = [v for v in valores if v is not None]
    return sum(valores) if valores else None


# (grupo de la fila 2 o "", encabezado, valor)
Columna = tuple[str, str, Callable[[Fila], object]]
COLUMNAS: list[Columna] = [
    ("", "ITEM", lambda f: f.numero),
    ("", "No. CARPETA", lambda f: f.p.numero_carpeta),
    (
        "",
        "PERSONA QUIEN RECIBE LA POSTULACIÓN",
        lambda f: _quien(f.p.recibido_por) if f.p.recibido_por_id else "",
    ),
    ("", "FECHA DE PRESENTACIÓN", lambda f: _fecha(f.p.fecha_presentacion)),
    ("", "TIPO DE RADICACIÓN", lambda f: "" if f.p.importada else "VIRTUAL"),
    ("", "No. RADICADO EN EL STICKER", lambda f: f.p.numero_radicado),
    ("", "FECHA DE STICKER DE RADICACIÓN", lambda f: f.p.fecha_radicado),
    (
        "INFORMACIÓN GENERAL DEL POSTULANTE",
        "NOMBRE COMPLETO DEL POSTULANTE",
        lambda f: _mayus(f"{f.persona.nombres} {f.persona.apellidos}"),
    ),
    ("", "TIPO DE DOCUMENTO", lambda f: _mayus(f.persona.get_tipo_documento_display())),
    ("", "NÚMERO DE DOCUMENTO", lambda f: f.persona.numero_documento),
    (
        "",
        "INCENTIVO",
        lambda f: (
            _mayus(f.principal.get_modalidad_display())
            if f.principal and f.principal.modalidad
            else ""
        ),
    ),
    (
        "",
        "SUBSIDIO Y/O APOYOS",
        lambda f: " / ".join(TEXTO_BENEFICIO[t] for t in TEXTO_BENEFICIO if t in f.beneficios),
    ),
    ("", "TIPO DE POSTULACIÓN", lambda f: _mayus(f.p.get_tramite_display())),
    ("", "DIRECCIÓN DE RESIDENCIA", lambda f: _mayus(f.contacto_dato("direccion"))),
    ("", "SECTOR", lambda f: _mayus(f.contacto_dato("sector"))),
    ("", "CORREO ELECTRÓNICO 1", lambda f: f.contacto_dato("correo_1")),
    ("", "CORREO ELECTRÓNICO 2", lambda f: f.contacto_dato("correo_2")),
    ("", "FECHA DE NACIMIENTO", lambda f: f.persona.fecha_nacimiento),
    ("", "EDAD", lambda f: f.edad()),
    ("", "GÉNERO", lambda f: _mayus(f.persona.genero)),
    ("", "CELULAR 1", lambda f: f.contacto_dato("celular_1")),
    ("", "CELULAR 2", lambda f: f.contacto_dato("celular_2")),
    ("DOCUMENTOS PRIMERA VEZ", "FORMULARIO FOEST FÍSICO", lambda f: f.documento("formulario")),
    (
        "",
        "FORMULARIO FOEST VIRTUAL",
        lambda f: "CUMPLE" if f.p.fecha_presentacion and f.formulario else "",
    ),
    ("", "FOTOGRAFÍA EN FORMULARIO", lambda f: f.documento("foto")),
    ("", "DOCUMENTO 150%", lambda f: f.documento("identidad")),
    ("", "DIPLOMA BACHILLER - PROFESIONAL", lambda f: f.documento("diploma")),
    ("", "ICFES - PRUEBAS SABER 11 - SABER PRO", lambda f: f.documento("icfes")),
    ("SISBEN", "GRUPO", lambda f: _sisben(f, "grupo")),
    ("", "CLASIFICACIÓN", lambda f: _sisben(f, "clasificacion")),
    ("", "SISBEN IV", lambda f: _sisben(f, "clasificacion")),
    ("", "BASE DE DATOS SISBEN III", lambda f: ""),
    ("", "ANTIGÜEDAD EN AÑOS", lambda f: ""),
    ("", "ESTADO", lambda f: f.documento("sisben")),
    ("", "GRUPO POBLACIONAL", _grupo_poblacional),
    ("ESCOLARIDAD", "CERTIFICADO DE ESCOLARIDAD", lambda f: f.documento("escolaridad")),
    ("", "AÑOS DEL CERTIFICADO DE ESCOLARIDAD", lambda f: ""),
    ("PROGRAMA EDUCATIVO", "UNIVERSIDAD", _institucion),
    (
        "",
        "NIT",
        lambda f: (
            f.academicos.programa.institucion.nit
            if f.academicos and f.academicos.programa_id
            else ""
        ),
    ),
    ("", "NIVEL DE ESTUDIO", _nivel),
    ("", "PROGRAMA", _programa),
    ("", "SEMESTRE", lambda f: f.academicos.semestre if f.academicos else None),
    ("", "PROMEDIO", lambda f: _numero(f.academicos.promedio) if f.academicos else None),
    (
        "",
        "Nº MATERIAS INSCRITAS",
        lambda f: f.academicos.materias_inscritas if f.academicos else None,
    ),
    ("", "ESTADO MATERIAS", lambda f: f.estado_materias()),
    (
        "",
        "MATERIAS PERDIDAS",
        lambda f: f.academicos.materias_perdidas if f.academicos else None,
    ),
    (
        "$ MATRÍCULA",
        "VALOR MATRICULA",
        lambda f: _numero(f.formulario.valor_matricula) if f.formulario else None,
    ),
    ("", "% BENEFICIO FOEST", lambda f: f.porcentaje()),
    ("", "VALOR APROBADO", lambda f: f.valor(f.principal)),
    ("CARTA DE INSTRUCCIONES Y PAGARÉ", "CARTA DE INSTRUCCIONES", lambda f: f.documento("carta")),
    ("", "PAGARÉ", lambda f: f.documento("pagare")),
    ("RESIDENCIA", "CERTIFICADO DE RESIDENCIA", lambda f: f.documento("residencia")),
    ("SUBSIDIO DE TRANSPORTE", "HORARIO", lambda f: f.documento("horario")),
    (
        "",
        "# DE DÍAS DE DESPLAZAMIENTO",
        lambda f: f.transporte.dias_semana if f.transporte else None,
    ),
    (
        "",
        "DESTINO",
        lambda f: (
            _mayus(f.formulario.ciudad_destino)
            if f.transporte and f.formulario and f.formulario.ciudad_destino_id
            else ""
        ),
    ),
    (
        "",
        "SEMANAS DE VIAJE",
        lambda f: f.transporte.regla.semanas if f.transporte and f.transporte.regla_id else None,
    ),
    (
        "",
        "VALOR DEL RECORRIDO",
        lambda f: (
            _numero(f.transporte.destino.valor_recorrido)
            if f.transporte and f.transporte.destino_id
            else None
        ),
    ),
    ("$ TRANSPORTE", "VALOR SUBSIDIO", lambda f: f.valor(f.transporte)),
    (
        "CERTIFICADO BANCARIO PARA PAGO DE SUBSIDIO DE TRANSPORTE",
        "ENTIDAD BANCARIA PARA PAGO DE SUB. TRANSPORTE",
        lambda f: "NEQUI" if f.formulario and f.formulario.nequi else "",
    ),
    ("", "ESTADO DE LA CUENTA", lambda f: f.documento("cuenta")),
    (
        "",
        "No. DE CUENTA (No. TELÉFONO)",
        lambda f: f.formulario.nequi if f.formulario else "",
    ),
    ("", "No. CÓDIGO TRANSACCIONAL (NEQUI)", lambda f: ""),
    ("$ APOYOS", "VALOR APOYOS (INVESTIGACIÓN, SOSTENIMIENTO Y MOVILIDAD)", _apoyos),
    ("SERVICIO SOCIAL", "REG. SER. SOCIAL (DEPENDENCIAS)", lambda f: ""),
    ("", "NUMERO DE HORAS", lambda f: ""),
    ("", "HORAS A FAVOR (CONVOCATORIAS ANTERIORES Y ACTUAL)", lambda f: ""),
    ("ESTUDIO DE SOLICITUD", "PERSONA QUE REVISÓ", lambda f: f.revisor()),
    (
        "RESULTADO ESTUDIO DE SOLICITUD",
        "RESULTADO INCENTIVO",
        lambda f: f.resultado([f.principal]),
    ),
    (
        "",
        "RESULTADO SUBSIDIO - APOYO",
        lambda f: f.resultado([f.beneficios.get(t) for t in (TipoBeneficio.TRANSPORTE, *APOYOS)]),
    ),
    ("", "CORTE", lambda f: f"CORTE No. {f.p.corte.numero}" if f.p.corte_id else ""),
    (
        "NOTIFICACIÓN",
        "NORMATIVIDAD DEL ESTUDIO DEL PROCESO",
        lambda f: _mayus(f"{f.p.regimen.nombre} ({f.p.regimen.codigo})"),
    ),
    ("", "FECHA DE NOTIFICACIÓN", lambda f: None),
    ("OBSERVACIONES", "PRIMERA", lambda f: (f.observaciones() + ["", ""])[0]),
    ("", "SEGUNDA", lambda f: (f.observaciones() + ["", ""])[1]),
    (
        "",
        "OBSERVACIÓN ESCRITA",
        lambda f: " | ".join(
            [
                *f.observaciones()[2:],
                *(b.observacion for b in f.beneficios.values() if b.observacion),
            ]
        ),
    ),
]
COLUMNAS_PESOS = {
    "VALOR MATRICULA",
    "VALOR APROBADO",
    "VALOR DEL RECORRIDO",
    "VALOR SUBSIDIO",
    "VALOR APOYOS (INVESTIGACIÓN, SOSTENIMIENTO Y MOVILIDAD)",
}


def consulta(postulaciones: QuerySet[Postulacion]) -> QuerySet[Postulacion]:
    """Trae de una vez todo lo que usa la exportación."""
    return postulaciones.select_related(
        "persona",
        "contacto",
        "corte",
        "regimen",
        "convocatoria",
        "recibido_por",
        "datos_academicos__programa__institucion",
        "formulario__ciudad_destino",
    ).prefetch_related(
        Prefetch("persona__contactos", queryset=Contacto.objects.order_by("-actualizado_en")),
        Prefetch(
            "beneficios",
            queryset=BeneficioSolicitado.objects.select_related("regla", "destino"),
        ),
        Prefetch(
            "documentos",
            queryset=DocumentoRequerido.objects.select_related("requisito__tipo_documento"),
        ),
        Prefetch(
            "documentos__revisiones",
            queryset=RevisionDocumento.objects.select_related("revisor"),
        ),
    )


def _estilo_encabezado(celda, fondo: str = AZUL, color: str = "FFFFFF") -> None:
    celda.font = Font(bold=True, color=color)
    celda.fill = PatternFill("solid", fgColor=fondo)
    celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    celda.border = BORDE


def _hoja_base(ws: Worksheet, filas: list[Fila], titulo: str) -> None:
    ultima = get_column_letter(len(COLUMNAS))
    ws.title = "BASE DE DATOS"
    ws["A1"] = "FONDO PARA LA EDUCACIÓN SUPERIOR DE TOCANCIPÁ - FOEST"
    ws["H1"] = titulo
    ws.merge_cells("A1:G2")
    ws.merge_cells(f"H1:{ultima}1")
    for celda in (ws["A1"], ws["H1"]):
        _estilo_encabezado(celda)
        celda.font = Font(bold=True, color="FFFFFF", size=14)
    # Fila 2: grupos de columnas, cada uno hasta el siguiente.
    inicios = [(i, g) for i, (g, _, _) in enumerate(COLUMNAS, start=1) if g]
    for n, (inicio, grupo) in enumerate(inicios):
        fin = inicios[n + 1][0] - 1 if n + 1 < len(inicios) else len(COLUMNAS)
        ws.cell(2, inicio, grupo)
        _estilo_encabezado(ws.cell(2, inicio), AMARILLO, "1A1A1A")
        if fin > inicio:
            ws.merge_cells(start_row=2, start_column=inicio, end_row=2, end_column=fin)
    for i, (_, encabezado, _) in enumerate(COLUMNAS, start=1):
        _estilo_encabezado(ws.cell(3, i, encabezado))
        ws.column_dimensions[get_column_letter(i)].width = max(12, min(len(encabezado) + 2, 36))
    ws.row_dimensions[3].height = 45
    for r, fila in enumerate(filas, start=4):
        for c, (_, encabezado, valor) in enumerate(COLUMNAS, start=1):
            celda = ws.cell(r, c, valor(fila))
            celda.border = BORDE
            if isinstance(celda.value, datetime.date):
                celda.number_format = "DD/MM/YYYY"
            elif encabezado in COLUMNAS_PESOS:
                celda.number_format = '"$" #,##0'
            elif encabezado == "% BENEFICIO FOEST" and isinstance(celda.value, float):
                celda.number_format = "0%"
    ws.freeze_panes = "K4"
    ws.auto_filter.ref = f"A3:{ultima}{max(3, len(filas) + 3)}"


def _hoja_tabla(ws: Worksheet, encabezados: list[str], filas: Iterable[list]) -> None:
    for c, encabezado in enumerate(encabezados, start=1):
        _estilo_encabezado(ws.cell(1, c, encabezado))
        ws.column_dimensions[get_column_letter(c)].width = max(12, min(len(encabezado) + 4, 40))
    total = 1
    for r, fila in enumerate(filas, start=2):
        total = r
        for c, valor in enumerate(fila, start=1):
            celda = ws.cell(r, c, valor)
            if isinstance(valor, datetime.date):
                celda.number_format = "DD/MM/YYYY"
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(encabezados))}{total}"


def _formulario(fila: Fila) -> list:
    fo = fila.formulario
    p = fila.p
    base = [p.persona.numero_documento, _mayus(f"{p.persona.nombres} {p.persona.apellidos}")]
    if fo is None:
        return base
    apoyos = dict(OtroApoyo.choices)
    dias = dict(DiaSemana.choices)
    return [
        *base,
        p.codigo_formulario,
        fo.lugar_expedicion,
        fo.get_estado_civil_display() if fo.estado_civil else "",
        fo.eps,
        fo.get_afiliacion_eps_display() if fo.afiliacion_eps else "",
        fo.sisben_categoria,
        fo.sisben_fecha_encuesta,
        _grupo_poblacional(fila),
        ", ".join(apoyos.get(a, a) for a in fo.otros_apoyos),
        fo.otro_apoyo_cual,
        {True: "SÍ", False: "NO"}.get(fo.trabaja, ""),
        fo.get_sector_laboral_display() if fo.sector_laboral else "",
        fo.empresa,
        fo.cargo,
        fo.get_vivienda_display() if fo.vivienda else "",
        fo.tiempo_vivienda,
        fo.estrato,
        fo.personas_a_cargo,
        fo.personas_hogar,
        fo.emergencia_nombre,
        fo.emergencia_parentesco,
        fo.emergencia_telefono,
        fo.emergencia_cedula,
        fo.emergencia_ocupacion,
        fo.emergencia_correo,
        fo.emergencia_direccion,
        fo.colegio,
        fo.fecha_grado,
        fo.icfes_puntaje,
        fo.icfes_anio,
        _numero(fo.promedio_once),
        fo.puesto_once,
        _numero(fo.valor_matricula),
        ", ".join(dias.get(d, d) for d in fo.dias_clase),
        str(fo.ciudad_destino) if fo.ciudad_destino_id else "",
        fo.nequi,
        "SÍ" if len([d for d in fo.declaraciones if d]) == 6 else "NO",
    ]


ENCABEZADOS_FORMULARIO = [
    "NÚMERO DE DOCUMENTO",
    "NOMBRE COMPLETO",
    "CÓDIGO DEL FORMULARIO",
    "DOCUMENTO EXPEDIDO EN",
    "ESTADO CIVIL",
    "EPS",
    "AFILIACIÓN A LA EPS",
    "CATEGORÍA SISBÉN",
    "FECHA ENCUESTA SISBÉN",
    "GRUPO POBLACIONAL (CON AUTORIZACIÓN)",
    "OTROS APOYOS",
    "OTRO APOYO, ¿CUÁL?",
    "¿TRABAJA?",
    "SECTOR LABORAL",
    "EMPRESA",
    "CARGO",
    "VIVIENDA",
    "TIEMPO EN LA VIVIENDA",
    "ESTRATO",
    "PERSONAS A CARGO",
    "PERSONAS EN EL HOGAR",
    "EMERGENCIA: NOMBRE",
    "EMERGENCIA: PARENTESCO",
    "EMERGENCIA: TELÉFONO",
    "EMERGENCIA: CÉDULA",
    "EMERGENCIA: OCUPACIÓN",
    "EMERGENCIA: CORREO",
    "EMERGENCIA: DIRECCIÓN",
    "COLEGIO",
    "FECHA DE GRADO",
    "PUNTAJE ICFES",
    "AÑO ICFES",
    "PROMEDIO GRADO ONCE",
    "PUESTO GRADO ONCE",
    "VALOR MATRÍCULA",
    "DÍAS DE CLASE",
    "DESTINO",
    "NEQUI",
    "DECLARACIONES ACEPTADAS",
]


def _documentos(filas: list[Fila]) -> Iterable[list]:
    for fila in filas:
        for d in fila.documentos:
            revision = next(iter(d.revisiones.all()), None)
            yield [
                fila.persona.numero_documento,
                _mayus(f"{fila.persona.nombres} {fila.persona.apellidos}"),
                d.requisito.tipo_documento.nombre,
                "SÍ" if d.requisito.obligatorio else "NO",
                TEXTO_DOCUMENTO.get(d.estado, d.estado),
                d.observacion,
                d.fecha_limite_correccion,
                _quien(revision.revisor) if revision else "",
                _fecha(revision.creado_en) if revision else None,
            ]


def libro(postulaciones: QuerySet[Postulacion], titulo: str) -> bytes:
    """Arma el Excel y lo devuelve como bytes."""
    filas = [Fila(n, p) for n, p in enumerate(consulta(postulaciones), start=1)]
    wb = Workbook()
    _hoja_base(wb.active, filas, titulo)
    _hoja_tabla(
        wb.create_sheet("FORMULARIO VIRTUAL"),
        ENCABEZADOS_FORMULARIO,
        (_formulario(f) for f in filas),
    )
    _hoja_tabla(
        wb.create_sheet("DOCUMENTOS"),
        [
            "NÚMERO DE DOCUMENTO",
            "NOMBRE COMPLETO",
            "DOCUMENTO",
            "OBLIGATORIO",
            "ESTADO",
            "OBSERVACIÓN",
            "PLAZO DE SUBSANACIÓN",
            "REVISADO POR",
            "FECHA DE REVISIÓN",
        ],
        _documentos(filas),
    )
    salida = BytesIO()
    wb.save(salida)
    return salida.getvalue()
