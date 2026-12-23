"""Formulario GE-F041 v3 (noviembre de 2025) diligenciado en PDF, con la foto y para firmar.

Reproduce las secciones y el orden del formato oficial con los datos que el estudiante
registró en la plataforma. El código del formulario permite a FOEST cotejar el escaneado
firmado con la postulación.
"""

from __future__ import annotations

import io
from xml.sax.saxutils import escape

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import LEGAL
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from apps.convocatorias.models import TipoBeneficio, Tramite

from . import formulario as servicio
from .models import (
    Archivo,
    DatosAcademicos,
    FormularioSolicitud,
    ModalidadBeneficio,
    Postulacion,
)
from .opciones import DiaSemana, GrupoPoblacional, OtroApoyo
from .textos import DECLARACIONES

CODIGO, VERSION, FECHA_FORMATO = "GE-F041", "3", "Noviembre de 2025"
AZUL = colors.HexColor("#1f3a93")
GRIS = colors.HexColor("#5b6485")
FONDO = colors.HexColor("#eef1fb")
LINEA = colors.HexColor("#9aa6cf")
ANCHO = 18.6 * cm

CHEQUEO = [
    (
        "DOCUMENTOS PRINCIPALES DE POSTULACIÓN (INCENTIVOS, SUBSIDIOS Y/O APOYOS).",
        [
            "CARPETA DE DOS TAPAS DE CARTÓN TAMAÑO OFICIO.",
            "UN GANCHO LEGAJADOR PLÁSTICO.",
            "FORMULARIO DE SOLICITUD DE BENEFICIOS PARA EL FONDO DE LA EDUCACIÓN SUPERIOR - FOEST.",
            "RESPUESTA DE INSCRIPCIÓN VIRTUAL DEL FONDO DE LA EDUCACIÓN SUPERIOR - FOEST.",
            "COPIA LEGIBLE DEL DOCUMENTO DE IDENTIDAD AMPLIADA A 150%.",
            "COPIA DIPLOMA BACHILLER.",
            "COPIA RESULTADO DE LAS PRUEBAS ICFES - SABER 11.",
            "CERTIFICADO DE ESCOLARIDAD: 5 AÑOS EN INSTITUCIONES OFICIALES Y NO OFICIALES DE "
            "TOCANCIPÁ (PRIMARIA Y/O SECUNDARIA)",
            "CERTIFICADO DE ESCOLARIDAD: 5 AÑOS EN INSTITUCIONES OFICIALES Y NO OFICIALES "
            "ALEDAÑAS A TOCANCIPÁ (PRIMARIA Y/O SECUNDARIA)",
            "CONSULTA SISBEN (5 AÑOS A LA FECHA DE ENCUESTA Y ESTAR ACTIVO A LA FECHA DE "
            "CONSULTA).",
            "CONSULTA SISBEN (3 AÑOS A LA FECHA DE ENCUESTA Y ESTAR ACTIVO A LA FECHA DE "
            "CONSULTA). (ESTUDIANTES DE RENOVACIÓN BENEFICIADOS S/N EL ACUERDO No. 12 DE 2016).",
            "CERTIFICADO DE RESIDENCIA EMITIDO POR LA ALCALDÍA MUNICIPAL DE TOCANCIPÁ",
            "COPIA DEL RECIBO DE PAGO DE LA UNIVERSIDAD Y/O CERTIFICACIÓN DE MATRÍCULA.",
            "CARTA DE INSTRUCCIONES Y PAGARÉ FIRMADA.",
        ],
    ),
    (
        "DOCUMENTOS ADICIONALES DE POSTULACIÓN DE INCENTIVOS ESPECIALES (EXCELENCIA ACADÉMICA, "
        "PRUEBAS SABER 11, MEJOR DEPORTISTA, A LA CULTURA Y SUPERACIÓN).",
        [
            "CERTIFICACIÓN EMITIDA POR LA INSTITUCIÓN EDUCATIVA EN DONDE SE ACREDITE QUE EL "
            "ESTUDIANTE OBTUVO EL MEJOR PROMEDIO ACADÉMICO.",
            "CERTIFICACIÓN EMITIDA POR LA SECRETARIA DE EDUCACIÓN EN DONDE CONSTE QUE EL "
            "ESTUDIANTE TUVO EL MEJOR PUNTAJE ICFES (SABER 11) A NIVEL MUNICIPAL.",
            "CERTIFICACIÓN EMITIDA POR LA INSTITUCIÓN EDUCATIVA EN DONDE SE ACREDITE QUE EL "
            "ESTUDIANTE OBTUVO ENTRE LOS CINCO (5) MEJORES PUNTAJE ICFES (SABER 11) A NIVEL "
            "MUNICIPAL",
            "CERTIFICACIÓN EMITIDA POR EL INSTITUTO MUNICIPAL DE RECREACIÓN Y DEPORTES DE "
            "TOCANCIPÁ - IMRDT Y ACTA DE LA JUNTA DE DEPORTES DESIGNANDO AL MEJOR DEPORTISTA.",
            "CERTIFICACIÓN Y ACTA DEL CONSEJO MUNICIPAL DE CULTURA DESIGNANDO EL INCENTIVO A LA "
            "CULTURA.",
            "CERTIFICACIÓN EMITIDA POR LA SECRETARÍA DE DESARROLLO E INTEGRACIÓN SOCIAL QUE "
            "CONSTE QUE PERTENECE AL PROGRAMA DE DISCAPACIDAD Y/O CERTIFICACIÓN MEDICA VIGENTE.",
        ],
    ),
    (
        "DOCUMENTOS ADICIONALES DE POSTULACIÓN AL SUBSIDIO DE TRANSPORTE.",
        [
            "HORARIO DETALLADO DE CLASES (PANTALLAZO CON DATOS DEL ESTUDIANTE) DESDE LA PÁGINA "
            "WEB DE LA UNIVERSIDAD (CERTIFICADO OPCIONAL).",
        ],
    ),
    (
        "DOCUMENTOS ADICIONALES DE POSTULACIÓN AL APOYO AL SOSTENIMIENTO - AS.",
        [
            "PRESUPUESTO DE GASTOS DE APOYO AL SOSTENIMIENTO.",
            "SOPORTES DE GASTOS DE SOSTENIMIENTO.",
        ],
    ),
    (
        "DOCUMENTOS ADICIONALES DE POSTULACIÓN AL APOYO A LA MOVILIDAD NACIONAL E "
        "INTERNACIONAL - AM.",
        [
            "PRESUPUESTO DE GASTOS DE APOYO A LA MOVILIDAD NACIONAL E INTERNACIONAL.",
            "SOPORTES DE GASTOS DE MOVILIDAD NACIONAL E INTERNACIONAL (CHECK-IN).",
        ],
    ),
    (
        "DOCUMENTOS ADICIONALES DE POSTULACIÓN AL APOYO A LA INVESTIGACIÓN.",
        ["CARTA DE INTENCIÓN", "ANTEPROYECTO DE INVESTIGACIÓN."],
    ),
    (
        "DOCUMENTOS ADICIONALES PARA RENOVACIÓN Y REINTEGRO DE INCENTIVOS, SUBSIDIOS Y/O APOYOS.",
        [
            "CERTIFICADO ORIGINAL DE NOTAS EXPEDIDO POR LA UNIVERSIDAD.",
            "CERTIFICADO Y REGISTRO DE HORAS SOCIALES REALIZADAS.",
        ],
    ),
]
OTROS_SUBSIDIOS_PDF = (
    (TipoBeneficio.TRANSPORTE, "Subsidio de transporte (ST)"),
    (TipoBeneficio.SOSTENIMIENTO, "Apoyo de sostenimiento (AS)"),
    (TipoBeneficio.MOVILIDAD, "Apoyo a la movilidad nacional e internacional (AM)"),
    (TipoBeneficio.INVESTIGACION, "Apoyo a la investigación (AI)"),
)
TRAMITES_PDF = (
    (Tramite.PRIMERA_VEZ, "Primera vez"),
    (Tramite.RENOVACION, "Renovación"),
    (Tramite.REINTEGRO, "Reintegro"),
)
VIVIENDAS_PDF = (("propia", "Propia"), ("familiar", "Familiar"), ("arrendada", "Arrendada"))

_base = getSampleStyleSheet()["Normal"]
E = {
    "t": ParagraphStyle("t", parent=_base, fontSize=7.6, leading=9.4),
    "n": ParagraphStyle("n", parent=_base, fontSize=7.6, leading=9.4, fontName="Helvetica-Bold"),
    "s": ParagraphStyle(
        "s",
        parent=_base,
        fontSize=8.2,
        leading=10,
        fontName="Helvetica-Bold",
        textColor=colors.white,
    ),
    "p": ParagraphStyle("p", parent=_base, fontSize=6.6, leading=8, textColor=GRIS),
    "titulo": ParagraphStyle(
        "titulo", parent=_base, fontSize=10.5, leading=13, fontName="Helvetica-Bold", alignment=1
    ),
}


def _x(marcado) -> str:
    return "<b>[X]</b>" if marcado else "[&nbsp;&nbsp;]"


def _v(valor) -> str:
    """Valor diligenciado, en negrilla para distinguirlo de las etiquetas."""
    if valor is None or valor == "":
        return ""
    return f"<b>{escape(str(valor))}</b>"


def _p(texto: str, estilo: str = "t") -> Paragraph:
    return Paragraph(texto, E[estilo])


def _fecha(valor) -> str:
    return valor.strftime("%d/%m/%Y") if valor else ""


def _si_no(valor) -> str:
    return f"Sí {_x(valor is True)}  No {_x(valor is False)}"


def _opciones(opciones, marcadas) -> str:
    return "  ".join(f"{escape(texto)} {_x(clave in marcadas)}" for clave, texto in opciones)


def _rejilla(filas, anchos, estilo_extra=()) -> Table:
    tabla = Table(filas, colWidths=anchos)
    tabla.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, LINEA),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                *estilo_extra,
            ]
        )
    )
    return tabla


def _celdas(pares, columnas: int = 4) -> Table:
    """Pares (etiqueta, valor) en una cuadrícula: etiqueta pequeña arriba, valor abajo."""
    filas, fila = [], []
    for etiqueta, valor in pares:
        fila.append(_p(f'<font size="6.4" color="#5b6485">{escape(etiqueta)}</font><br/>{valor}'))
        if len(fila) == columnas:
            filas.append(fila)
            fila = []
    if fila:
        filas.append(fila + [""] * (columnas - len(fila)))
    return _rejilla(filas, [ANCHO / columnas] * columnas)


def _seccion(texto: str) -> Table:
    tabla = Table([[_p(escape(texto), "s")]], colWidths=[ANCHO])
    tabla.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), AZUL),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return tabla


def _encabezado() -> Table:
    codigo = _rejilla(
        [
            [_p("Código"), _p(_v(CODIGO))],
            [_p("Versión"), _p(_v(VERSION))],
            [_p("Fecha"), _p(_v(FECHA_FORMATO))],
        ],
        [1.4 * cm, 2.6 * cm],
    )
    tabla = Table(
        [
            [
                _p("ALCALDÍA MUNICIPAL DE TOCANCIPÁ<br/>Secretaría de Educación", "n"),
                _p(
                    "FORMULARIO DE SOLICITUD DE BENEFICIOS PARA EL FONDO DE LA EDUCACIÓN "
                    "SUPERIOR - FOEST",
                    "titulo",
                ),
                codigo,
            ]
        ],
        colWidths=[4.2 * cm, 10.2 * cm, 4.2 * cm],
    )
    tabla.setStyle(
        TableStyle([("BOX", (0, 0), (-1, -1), 0.8, AZUL), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")])
    )
    return tabla


def _uso_foest_y_foto(imagen: bytes | None) -> Table:
    uso = Table(
        [
            [_p("<b>Espacio para uso exclusivo del FOEST</b>"), _p("Fecha: ____ / ____ / ______")],
            [_p("Nombre de quien revisó y Vo. Bo. para radicado:"), ""],
        ],
        colWidths=[8.4 * cm, 6.2 * cm],
        rowHeights=[None, 0.9 * cm],
    )
    uso.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, LINEA)]))
    if imagen:
        contenido, ancho, alto = Image(io.BytesIO(imagen), 3 * cm, 4 * cm), 3 * cm, 4 * cm
    else:
        contenido = _p("PEGUE SU FOTO AQUÍ<br/>(OBLIGATORIO)<br/>3 × 4", "n")
        ancho, alto = 3.4 * cm, 3.2 * cm
    foto = Table([[contenido]], colWidths=[ancho], rowHeights=[alto])
    foto.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.8, colors.black),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("PADDING", (0, 0), (-1, -1), 0 if imagen else 3),
            ]
        )
    )
    tabla = Table([[uso, foto]], colWidths=[15.2 * cm, 3.4 * cm])
    tabla.setStyle(
        TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)])
    )
    return tabla


def _seccion_estudiante(persona, contacto, f) -> list:
    c = contacto
    sisben = " · ".join(x for x in (f.sisben_categoria, _fecha(f.sisben_fecha_encuesta)) if x)
    tipos_doc = (("CC", "CC"), ("TI", "TI"), ("PPT", "PS"))
    a_cargo = "" if f.personas_a_cargo is None else f.personas_a_cargo
    return [
        _seccion("1. DATOS DEL ESTUDIANTE (CAMPO OBLIGATORIO)"),
        _celdas(
            [
                ("Apellidos y nombres completos", _v(f"{persona.apellidos} {persona.nombres}")),
                ("Tipo de documento", _opciones(tipos_doc, {persona.tipo_documento})),
                ("N.º de identificación", _v(persona.numero_documento)),
                ("Expedido en", _v(f.lugar_expedicion)),
                ("Dirección", _v(c.direccion if c else "")),
                ("Sector", _v(c.sector if c else "")),
                ("Correo electrónico 1", _v(c.correo_1 if c else "")),
                ("Correo electrónico 2", _v(c.correo_2 if c else "")),
                ("Fecha de nacimiento", _v(_fecha(persona.fecha_nacimiento))),
                ("Género", _v(persona.genero)),
                ("Estado civil", _v(f.get_estado_civil_display() if f.estado_civil else "")),
                ("EPS", _v(f.eps)),
                ("N.º de celular 1", _v(c.celular_1 if c else "")),
                ("N.º de celular 2", _v(c.celular_2 if c else "")),
                (
                    "Afiliación a EPS",
                    _v(f.get_afiliacion_eps_display() if f.afiliacion_eps else ""),
                ),
                ("Categoría y fecha de encuesta vigente del Sisbén", _v(sisben)),
            ]
        ),
        _p(
            "¿Pertenece a alguno de estos grupos? "
            + _opciones(GrupoPoblacional.choices, f.grupos_poblacionales)
            + (f" ¿Cuál? {_v(f.grupo_otro)}" if f.grupo_otro else "")
        ),
        Spacer(1, 3),
        _seccion("INFORMACIÓN LABORAL DEL POSTULANTE"),
        _celdas(
            [
                ("¿Trabaja actualmente?", _si_no(f.trabaja)),
                (
                    "Sector laboral",
                    _opciones((("publico", "Público"), ("privado", "Privado")), {f.sector_laboral}),
                ),
                ("Nombre de la empresa", _v(f.empresa)),
                ("Cargo", _v(f.cargo)),
            ]
        ),
        _seccion("INFORMACIÓN DEL HOGAR (NÚCLEO FAMILIAR)"),
        _celdas(
            [
                (
                    "La vivienda en la que actualmente vive es",
                    _opciones(VIVIENDAS_PDF, {f.vivienda}),
                ),
                ("¿Cuánto tiempo lleva viviendo allí?", _v(f.tiempo_vivienda)),
                ("Estrato (según su recibo de la luz)", _v(f.estrato)),
                (
                    "N.º de personas a cargo / personas en el núcleo familiar",
                    _v(f"{a_cargo} / {f.personas_hogar or ''}"),
                ),
            ]
        ),
        _seccion("CONTACTO FAMILIAR DE EMERGENCIA"),
        _celdas(
            [
                ("Nombre", _v(f.emergencia_nombre)),
                ("Cédula", _v(f.emergencia_cedula)),
                ("Teléfono", _v(f.emergencia_telefono)),
                ("Ocupación", _v(f.emergencia_ocupacion)),
                ("Parentesco", _v(f.emergencia_parentesco)),
                ("Correo electrónico", _v(f.emergencia_correo)),
                ("Dirección", _v(f.emergencia_direccion)),
            ]
        ),
    ]


def _seccion_solicitud(postulacion, f, a, tipos, modalidad) -> list:
    especiales = [m for m in ModalidadBeneficio if not m.value.startswith("linea")]
    lineas = [m for m in ModalidadBeneficio if m.value.startswith("linea")]
    columnas = [
        "<br/>".join(f"{t} {_x(postulacion.tramite == k)}" for k, t in TRAMITES_PDF),
        "<br/>".join(f"{escape(m.label)} {_x(modalidad == m.value)}" for m in especiales),
        "<br/>".join(f"{escape(m.label)} {_x(modalidad == m.value)}" for m in lineas),
    ]
    solicitud = _rejilla(
        [
            [
                _p("<b>Solicitud es por</b>"),
                _p("<b>Incentivos especiales</b>"),
                _p("<b>Incentivos a la formación</b>"),
            ],
            [_p(texto) for texto in columnas],
        ],
        [3.6 * cm, 7.2 * cm, 7.8 * cm],
        [("BACKGROUND", (0, 0), (-1, 0), FONDO)],
    )
    valor = f"{int(f.valor_matricula):,}".replace(",", ".") if f.valor_matricula is not None else ""
    if a.programa_id:
        programa = f"{a.programa.institucion} · {a.programa.nombre}"
    else:
        programa = " · ".join(x for x in (a.institucion_texto, a.programa_texto) if x)
    icfes = " / ".join(str(x) for x in (f.icfes_puntaje, f.icfes_anio) if x)
    once = " / ".join(str(x) for x in (f.promedio_once, f.puesto_once) if x)
    return [
        Spacer(1, 3),
        _seccion("2. MARQUE CON UNA EQUIS (X) LOS SIGUIENTES CAMPOS DE ACUERDO A SU SOLICITUD"),
        _p(
            "Mediante la suscripción del presente formulario, manifiesto mi intención expresa e "
            "irrevocable de aplicar a los siguientes beneficios que indico a continuación."
        ),
        solicitud,
        _p("<b>OTROS SUBSIDIOS Y/O APOYOS:</b> " + _opciones(OTROS_SUBSIDIOS_PDF, tipos)),
        Spacer(1, 3),
        _seccion("INFORMACIÓN DE EDUCACIÓN MEDIA (BACHILLERATO) - Sólo estudiantes nuevos"),
        _celdas(
            [
                ("Institución de educación media (bachillerato)", _v(f.colegio)),
                ("Fecha de graduación", _v(_fecha(f.fecha_grado))),
                ("Puntaje del ICFES - Saber 11 / Año de presentación", _v(icfes)),
                ("Promedio de notas de grado once / Puesto", _v(once)),
            ]
        ),
        _seccion("INFORMACIÓN DEL PROGRAMA DE EDUCACIÓN SUPERIOR"),
        _celdas(
            [
                ("Institución de educación superior y carrera universitaria", _v(programa)),
                ("Ciudad / Sede", _v(" / ".join(x for x in (a.ciudad, a.sede) if x))),
                ("Nivel", _v(a.get_nivel_display() if a.nivel else "")),
                ("Modalidad", _v(a.get_modalidad_display() if a.modalidad else "")),
                ("Semestre que ingresa", _v(a.semestre)),
                ("Horario", _v(a.get_horario_display() if a.horario else "")),
                ("Registro SNIES", _v(a.snies)),
                (
                    "Continúa con el programa y la institución del semestre anterior",
                    _si_no(a.continua_mismo_programa),
                ),
            ]
        ),
        _seccion(
            "SI USTED ES UNA RENOVACIÓN O REINTEGRO, DILIGENCIE LOS SIGUIENTES CAMPOS "
            "(CAMPO OBLIGATORIO)"
        ),
        _p("Manifiesto que para el semestre anterior obtuve:"),
        _celdas(
            [
                ("Promedio del semestre", _v(a.promedio)),
                ("N.º de materias inscritas", _v(a.materias_inscritas)),
                ("Aprobadas", _v(a.materias_aprobadas)),
                ("Perdidas", _v(a.materias_perdidas)),
            ]
        ),
        _p(
            "Nota: Recuerde que la información manifestada aquí debe coincidir con el "
            "certificado de notas aportado.",
            "p",
        ),
        _seccion("VALOR DE MATRÍCULA (CAMPO OBLIGATORIO)"),
        _celdas(
            [
                (
                    "Declaro que el valor a cancelar dentro del pago ordinario para este "
                    "semestre es $",
                    _v(valor),
                ),
                ("En letras", _v(servicio.en_letras(f.valor_matricula))),
            ],
            columnas=2,
        ),
        _p(
            "Según consta en el recibo de pago que se adjunta. Para los programas en donde se "
            "manejen ciclos trimestrales, el valor deberá corresponder a dos trimestres. Recuerde "
            "que el pago que se realiza es semestral. Nota: El valor debe coincidir con el valor "
            "del recibo aportado.",
            "p",
        ),
        _seccion("INFORMACIÓN PARA EL SUBSIDIO DE TRANSPORTE"),
        _p(
            "Declaro que asisto a clases los días indicados: "
            + _opciones(DiaSemana.choices, f.dias_clase)
        ),
        _celdas(
            [
                (
                    "Destino (ciudad o municipio)",
                    _v(str(f.ciudad_destino) if f.ciudad_destino_id else ""),
                ),
                (
                    "Giro de recursos: el número de celular donde tengo activa mi cuenta de "
                    "Nequi es",
                    _v(f.nequi),
                ),
            ],
            columnas=2,
        ),
        _p(
            "Nota: La información diligenciada y seleccionada debe ser conforme al horario "
            "adjunto en la documentación presentada. Si no lo trae se tomará por no solicitado. "
            "Recuerde que este número no debe ser modificado hasta tanto se reciba el subsidio "
            "de transporte.",
            "p",
        ),
    ]


def _seccion_declaraciones_y_chequeo(persona, f) -> list:
    marcadas = list(f.declaraciones) + [False] * len(DECLARACIONES)
    declaraciones = _rejilla(
        [
            [_p(f"{i}. {escape(texto)}"), _p(f"Sí {_x(marcadas[i - 1])}")]
            for i, texto in enumerate(DECLARACIONES, start=1)
        ],
        [16.8 * cm, 1.8 * cm],
    )
    filas = [
        [
            _p("<b>N.º</b>"),
            _p("<b>REQUISITOS PARA POSTULARSE AL FOEST</b>"),
            _p("<b>Presenta</b>"),
            _p("<b>No presenta</b>"),
            _p("<b>No aplica</b>"),
        ]
    ]
    estilo = [("BACKGROUND", (0, 0), (-1, 0), FONDO)]
    numero = 0
    for grupo, documentos in CHEQUEO:
        filas.append([_p(f"<b>{escape(grupo)}</b>"), "", "", "", ""])
        fila = len(filas) - 1
        estilo += [("SPAN", (0, fila), (-1, fila)), ("BACKGROUND", (0, fila), (-1, fila), FONDO)]
        for documento in documentos:
            numero += 1
            filas.append([_p(str(numero)), _p(escape(documento)), "", "", ""])
    chequeo = _rejilla(filas, [0.8 * cm, 13.6 * cm, 1.4 * cm, 1.4 * cm, 1.4 * cm], estilo)
    firmas = Table(
        [
            ["", ""],
            [
                _p("FIRMA SOLICITANTE"),
                _p("FIRMA REPRESENTANTE LEGAL (Sólo si es menor de edad)."),
            ],
            [
                _p(f"{persona.get_tipo_documento_display()} {escape(persona.numero_documento)}"),
                _p("C.C."),
            ],
        ],
        colWidths=[9.3 * cm, 9.3 * cm],
        rowHeights=[1.6 * cm, None, None],
    )
    firmas.setStyle(
        TableStyle(
            [
                ("LINEABOVE", (0, 1), (-1, 1), 0.8, colors.black),
                ("RIGHTPADDING", (0, 0), (-1, -1), 18),
            ]
        )
    )
    revision = Table(
        [
            [_p("<b>OBSERVACIONES</b>"), ""],
            ["", ""],
            [_p("<b>REVISADO POR</b> — Nombre:"), _p("Sello de aprobación / Visto bueno / Fecha:")],
        ],
        colWidths=[9.3 * cm, 9.3 * cm],
        rowHeights=[None, 1.4 * cm, 1.2 * cm],
    )
    revision.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, LINEA),
                ("SPAN", (0, 1), (1, 1)),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    return [
        Spacer(1, 6),
        _seccion("3. MARQUE CON UNA EQUIS (X) LAS SIGUIENTES DECLARACIONES"),
        declaraciones,
        Spacer(1, 6),
        _seccion("4. CHEQUEO DE DOCUMENTOS (ESPACIO DE USO EXCLUSIVO DEL PROGRAMA FOEST)"),
        _p(
            "Según la postulación recepcionada, marque con una equis (X) los documentos "
            "presentados conforme a los incentivos, subsidios y/o apoyos solicitados por el "
            "usuario."
        ),
        chequeo,
        Spacer(1, 8),
        KeepTogether([_p("Cordialmente."), Spacer(1, 4), firmas, Spacer(1, 8), revision]),
    ]


def _contenido(postulacion: Postulacion, imagen: bytes | None) -> list:
    persona = postulacion.persona
    contacto = persona.contactos.order_by("-actualizado_en").first()
    f = FormularioSolicitud.objects.filter(postulacion=postulacion).first()
    f = f or FormularioSolicitud(postulacion=postulacion)
    a = DatosAcademicos.objects.filter(postulacion=postulacion).first() or DatosAcademicos()
    tipos = set(postulacion.beneficios.values_list("tipo", flat=True))
    modalidad = servicio.modalidad_actual(postulacion)
    otro = f" ¿Cuál? {_v(f.otro_apoyo_cual)}" if f.otro_apoyo_cual else ""
    return [
        _encabezado(),
        Spacer(1, 4),
        _uso_foest_y_foto(imagen),
        Spacer(1, 3),
        _p(
            "<b>LEA ATENTAMENTE ANTES DE DILIGENCIAR EL FORMULARIO.</b> Por favor diligencie "
            "los campos necesarios para que su solicitud sea tramitada. De lo contrario, su "
            "solicitud no será procesada."
        ),
        Spacer(1, 3),
        _p(
            "* ¿Recibe usted alguno de los siguientes subsidios, incentivos o apoyos? "
            + _opciones(OtroApoyo.choices, f.otros_apoyos)
            + otro
        ),
        Spacer(1, 4),
        *_seccion_estudiante(persona, contacto, f),
        *_seccion_solicitud(postulacion, f, a, tipos, modalidad),
        *_seccion_declaraciones_y_chequeo(persona, f),
    ]


def generar(postulacion: Postulacion, foto: Archivo | None = None) -> bytes:
    """El PDF listo para firmar. Sin foto deja el recuadro para pegarla a mano."""
    imagen = None
    if foto:
        with foto.archivo.open("rb") as archivo:
            imagen = archivo.read()
    generado = timezone.localtime().strftime("%d/%m/%Y %H:%M")

    def pie(lienzo, documento):
        lienzo.saveState()
        lienzo.setFont("Helvetica", 6.8)
        lienzo.setFillColor(GRIS)
        lienzo.drawString(
            1.5 * cm,
            0.9 * cm,
            f"{CODIGO} v{VERSION} · Diligenciado en la plataforma FOEST · Código del formulario "
            f"{postulacion.codigo_formulario} · generado {generado}",
        )
        lienzo.drawRightString(LEGAL[0] - 1.5 * cm, 0.9 * cm, f"Página {documento.page}")
        lienzo.restoreState()

    salida = io.BytesIO()
    documento = SimpleDocTemplate(
        salida,
        pagesize=LEGAL,
        leftMargin=1.5 * cm,
        rightMargin=1.5 * cm,
        topMargin=1.2 * cm,
        bottomMargin=1.4 * cm,
        title=f"{CODIGO} Formulario de solicitud FOEST {postulacion.convocatoria.periodo}",
        author="FOEST · Alcaldía de Tocancipá",
    )
    documento.build(_contenido(postulacion, imagen), onFirstPage=pie, onLaterPages=pie)
    return salida.getvalue()
