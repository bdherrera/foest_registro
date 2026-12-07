"""Formulario de postulación en PDF para imprimir, firmar y cargar escaneado.

Se arma con los datos que el estudiante registró en la plataforma. El código del formulario
y la fecha de generación permiten a FOEST cotejar el escaneado firmado con la postulación.
El formato oficial (GE-F041) puede reemplazar este diseño cuando se confirme su versión.
"""

from __future__ import annotations

import io

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .models import DatosAcademicos, Postulacion

AZUL = colors.HexColor("#2643c4")
AMARILLO = colors.HexColor("#ffd60a")
GRIS = colors.HexColor("#5b6485")
BORDE = colors.HexColor("#d5dbf3")

DECLARACION = (
    "Declaro bajo la gravedad de juramento que la información registrada en este formulario y "
    "en la plataforma FOEST es verdadera, que los documentos cargados corresponden a los "
    "originales que conservo y que entregaré en la carpeta física, y que conozco las "
    "condiciones del Fondo para la Educación Superior de Tocancipá según el régimen indicado. "
    "Entiendo que la información falsa da lugar al rechazo de la postulación y a las acciones "
    "legales que correspondan."
)
AUTORIZACION = (
    "Autorizo al Municipio de Tocancipá (Secretaría de Educación, FOEST) para tratar mis datos "
    "personales con el fin de gestionar mi postulación, el beneficio y su seguimiento, conforme "
    "a la Ley 1581 de 2012 y su política de tratamiento de datos. Conozco mis derechos a "
    "conocer, actualizar, rectificar y suprimir mis datos."
)


def _estilos():
    base = getSampleStyleSheet()
    return {
        "titulo": ParagraphStyle(
            "titulo", parent=base["Title"], textColor=AZUL, fontSize=16, spaceAfter=2
        ),
        "subtitulo": ParagraphStyle(
            "subtitulo", parent=base["Normal"], alignment=TA_CENTER, textColor=GRIS, fontSize=9
        ),
        "seccion": ParagraphStyle(
            "seccion",
            parent=base["Heading3"],
            textColor=colors.white,
            backColor=AZUL,
            fontSize=10,
            leading=14,
            borderPadding=(3, 4, 3, 4),
            spaceBefore=10,
            spaceAfter=6,
        ),
        "texto": ParagraphStyle("texto", parent=base["Normal"], fontSize=9, leading=12),
        "pequeno": ParagraphStyle(
            "pequeno", parent=base["Normal"], fontSize=7.5, leading=10, textColor=GRIS
        ),
    }


def _tabla(filas, anchos, estilos, encabezado=False):
    datos = [[Paragraph(str(c), estilos["texto"]) for c in fila] for fila in filas]
    tabla = Table(datos, colWidths=anchos)
    estilo = [
        ("GRID", (0, 0), (-1, -1), 0.5, BORDE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    if encabezado:
        estilo.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f3f5fd")))
    else:
        estilo.append(("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f3f5fd")))
    tabla.setStyle(TableStyle(estilo))
    return tabla


def _pie(postulacion: Postulacion, generado: str):
    def dibujar(lienzo, documento):
        lienzo.saveState()
        lienzo.setFillColor(AMARILLO)
        lienzo.rect(0, LETTER[1] - 0.35 * cm, LETTER[0], 0.35 * cm, stroke=0, fill=1)
        lienzo.setFont("Helvetica", 7.5)
        lienzo.setFillColor(GRIS)
        lienzo.drawString(
            1.8 * cm,
            1.1 * cm,
            f"Código del formulario {postulacion.codigo_formulario} · generado {generado}",
        )
        lienzo.drawRightString(LETTER[0] - 1.8 * cm, 1.1 * cm, f"Página {documento.page}")
        lienzo.restoreState()

    return dibujar


def generar(postulacion: Postulacion) -> bytes:
    estilos = _estilos()
    persona = postulacion.persona
    contacto = persona.contactos.order_by("-actualizado_en").first()
    academicos = DatosAcademicos.objects.filter(postulacion=postulacion).first()
    generado = timezone.localtime().strftime("%d/%m/%Y %H:%M")
    ancho = LETTER[0] - 3.6 * cm

    contenido = [
        Paragraph("FORMULARIO DE POSTULACIÓN FOEST", estilos["titulo"]),
        Paragraph(
            "Fondo para la Educación Superior de Tocancipá · Secretaría de Educación · "
            f"Convocatoria {postulacion.convocatoria.periodo}",
            estilos["subtitulo"],
        ),
        Spacer(1, 6),
        _tabla(
            [
                ["Código del formulario", postulacion.codigo_formulario],
                ["Trámite", postulacion.get_tramite_display()],
                ["Régimen", str(postulacion.regimen)],
                [
                    "Beneficios solicitados",
                    ", ".join(b.get_tipo_display() for b in postulacion.beneficios.all())
                    or "Ninguno",
                ],
            ],
            [5 * cm, ancho - 5 * cm],
            estilos,
        ),
        Paragraph("1. Datos personales", estilos["seccion"]),
        _tabla(
            [
                ["Nombres y apellidos", f"{persona.nombres} {persona.apellidos}"],
                [
                    "Documento",
                    f"{persona.get_tipo_documento_display()} {persona.numero_documento}",
                ],
                [
                    "Fecha de nacimiento",
                    persona.fecha_nacimiento.strftime("%d/%m/%Y")
                    if persona.fecha_nacimiento
                    else "",
                ],
                ["Correo", contacto.correo_1 if contacto else ""],
                [
                    "Celular",
                    " · ".join(x for x in (contacto.celular_1, contacto.celular_2) if x)
                    if contacto
                    else "",
                ],
                [
                    "Dirección",
                    " · ".join(x for x in (contacto.direccion, contacto.sector) if x)
                    if contacto
                    else "",
                ],
            ],
            [5 * cm, ancho - 5 * cm],
            estilos,
        ),
        Paragraph("2. Datos académicos", estilos["seccion"]),
        _tabla(
            [
                [
                    "Institución y programa",
                    (academicos.programa_texto or str(academicos.programa or ""))
                    if academicos
                    else "",
                ],
                ["Semestre a cursar", academicos.semestre if academicos else ""],
                [
                    "Promedio último semestre",
                    academicos.promedio if academicos and academicos.promedio is not None else "",
                ],
                [
                    "Materias inscritas / perdidas",
                    f"{academicos.materias_inscritas} / {academicos.materias_perdidas or 0}"
                    if academicos and academicos.materias_inscritas is not None
                    else "",
                ],
            ],
            [5 * cm, ancho - 5 * cm],
            estilos,
        ),
        Paragraph("3. Documentos de la carpeta", estilos["seccion"]),
    ]
    filas = [["Documento", "Estado en la plataforma", "Entregado (FOEST)"]]
    documentos = postulacion.documentos.select_related("requisito__tipo_documento").order_by(
        "-requisito__obligatorio", "requisito__tipo_documento__nombre"
    )
    for d in documentos:
        nombre = str(d.requisito.tipo_documento)
        if not d.requisito.obligatorio:
            nombre += " (opcional)"
        filas.append([nombre, d.get_estado_display(), ""])
    contenido.append(_tabla(filas, [ancho * 0.55, ancho * 0.28, ancho * 0.17], estilos, True))

    firma = Table(
        [
            ["", "", ""],
            ["Firma del estudiante", "", "Huella (índice derecho)"],
            [f"{persona.get_tipo_documento_display()} {persona.numero_documento}", "", ""],
        ],
        colWidths=[ancho * 0.55, ancho * 0.1, ancho * 0.35],
        rowHeights=[1.8 * cm, None, None],
    )
    firma.setStyle(
        TableStyle(
            [
                ("LINEABOVE", (0, 1), (0, 1), 0.8, colors.black),
                ("BOX", (2, 0), (2, 0), 0.8, colors.black),
                ("FONTSIZE", (0, 1), (-1, -1), 8),
                ("TEXTCOLOR", (0, 2), (-1, 2), GRIS),
            ]
        )
    )
    contenido.append(
        KeepTogether(
            [
                Paragraph("4. Declaración y autorización", estilos["seccion"]),
                Paragraph(DECLARACION, estilos["texto"]),
                Spacer(1, 4),
                Paragraph(AUTORIZACION, estilos["texto"]),
                Spacer(1, 6),
                Paragraph("Fecha de firma: ______ / ______ / __________", estilos["texto"]),
                Spacer(1, 8),
                firma,
                Spacer(1, 8),
                Paragraph(
                    "Imprima este formulario, fírmelo, escanéelo o tómele una foto y cárguelo "
                    "en la plataforma como «Formulario firmado». El original va en la carpeta "
                    "física que radica en la Alcaldía. Si cambia sus datos después de imprimirlo, "
                    "descárguelo y fírmelo de nuevo.",
                    estilos["pequeno"],
                ),
            ]
        )
    )

    salida = io.BytesIO()
    documento = SimpleDocTemplate(
        salida,
        pagesize=LETTER,
        leftMargin=1.8 * cm,
        rightMargin=1.8 * cm,
        topMargin=1.5 * cm,
        bottomMargin=1.8 * cm,
        title=f"Formulario FOEST {postulacion.convocatoria.periodo}",
        author="FOEST · Alcaldía de Tocancipá",
    )
    pie = _pie(postulacion, generado)
    documento.build(contenido, onFirstPage=pie, onLaterPages=pie)
    return salida.getvalue()
