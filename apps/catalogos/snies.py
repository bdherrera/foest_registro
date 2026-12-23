"""Importa instituciones y programas desde el listado del SNIES (Excel).

Lo usan el comando ``importar_programas`` y la página del coordinador. Solo toma los programas
activos. Se puede repetir: actualiza por código SNIES y nunca borra; los programas que salen del
listado quedan inactivos para que no se ofrezcan, sin romper postulaciones antiguas.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import BinaryIO
from zipfile import BadZipFile

from django.db import transaction

from apps.postulaciones.importador import normalizar, texto

from .models import Institucion, NivelFormacion, Programa

HOJA = "Programas"
FILAS_DE_TITULO = 15  # el encabezado puede venir después de unas filas de título
# Si el listado nuevo trae menos de esta parte de los programas activos, casi seguro es un
# archivo equivocado o incompleto: cargarlo dejaría sin programas a los estudiantes.
PROPORCION_MINIMA = 0.5
COLUMNAS = {
    "institucion": "NOMBRE INSTITUCION",
    "snies": "CODIGO SNIES DEL PROGRAMA",
    "nombre": "NOMBRE DEL PROGRAMA",
    "estado": "ESTADO PROGRAMA",
    "nivel": "NIVEL DE FORMACION",
    "nivel_academico": "NIVEL ACADEMICO",
    "modalidad": "MODALIDAD",
    "departamento": "DEPARTAMENTO OFERTA PROGRAMA",
    "municipio": "MUNICIPIO OFERTA PROGRAMA",
}


def nivel_de(formacion: str, academico: str) -> str:
    f = normalizar(formacion)
    if normalizar(academico) == "POSGRADO" or any(
        x in f for x in ("ESPECIALIZACION", "MAESTRIA", "DOCTORADO")
    ):
        return NivelFormacion.POSGRADO
    if "TECNICA" in f:
        return NivelFormacion.TECNICO
    if "TECNOLOG" in f:
        return NivelFormacion.TECNOLOGO
    return NivelFormacion.PROFESIONAL


class ListadoInvalido(Exception):
    """El archivo no sirve como listado del SNIES. El mensaje es para el usuario."""


@dataclass(frozen=True)
class Resultado:
    nuevos: int
    actualizados: int
    inactivos: int
    instituciones: int


def _encabezado(hoja) -> tuple[int, dict[str, int]] | None:
    """Número de la fila de encabezados y posición de cada columna, si la hoja las tiene."""
    for numero, valores in enumerate(
        hoja.iter_rows(max_row=FILAS_DE_TITULO, values_only=True), start=1
    ):
        nombres = [normalizar(v).replace("_", " ") for v in valores]
        if all(columna in nombres for columna in COLUMNAS.values()):
            return numero, {campo: nombres.index(col) for campo, col in COLUMNAS.items()}
    return None


def _leer(archivo: str | BinaryIO) -> list[dict[str, str]]:
    """Programas activos del listado, uno por código SNIES."""
    import openpyxl

    try:
        libro = openpyxl.load_workbook(archivo, read_only=True, data_only=True)
    except (OSError, KeyError, ValueError, BadZipFile) as error:
        raise ListadoInvalido("No se pudo abrir. Debe ser un archivo de Excel (.xlsx)") from error
    try:
        # Primero la hoja "Programas"; si no está, cualquiera que tenga las columnas del SNIES.
        for hoja in sorted(libro.worksheets, key=lambda h: h.title != HOJA):
            encabezado = _encabezado(hoja)
            if encabezado:
                break
        else:
            raise ListadoInvalido(
                "Ninguna hoja tiene las columnas del SNIES: " + ", ".join(COLUMNAS.values())
            )
        fila_titulos, indice = encabezado
        programas = {}
        for valores in hoja.iter_rows(min_row=fila_titulos + 1, values_only=True):
            fila = {c: texto(valores[i]) if i < len(valores) else "" for c, i in indice.items()}
            if fila["snies"] and fila["nombre"] and normalizar(fila["estado"]) == "ACTIVO":
                programas[fila["snies"]] = fila
    finally:
        libro.close()
    if not programas:
        raise ListadoInvalido("El listado no trae ningún programa activo")
    return list(programas.values())


@transaction.atomic
def importar(archivo: str | BinaryIO, forzar: bool = False) -> Resultado:
    filas = _leer(archivo)
    activos = Programa.objects.exclude(snies="").filter(activo=True).count()
    if not forzar and len(filas) < activos * PROPORCION_MINIMA:
        raise ListadoInvalido(
            f"El listado trae {len(filas)} programas activos y hoy hay {activos}. Parece "
            "incompleto, así que no se cambió nada"
        )
    instituciones = {i.nombre_oficial: i for i in Institucion.objects.all()}
    existentes = {p.snies: p for p in Programa.objects.exclude(snies="")}
    nuevos, actualizados = [], []
    campos: list[str] = []
    for fila in filas:
        nombre_ies = fila["institucion"][:200]
        if nombre_ies not in instituciones:
            instituciones[nombre_ies] = Institucion.objects.create(nombre_oficial=nombre_ies)
        datos = {
            "institucion": instituciones[nombre_ies],
            "nombre": fila["nombre"][:200],
            "nivel": nivel_de(fila["nivel"], fila["nivel_academico"]),
            "modalidad": fila["modalidad"][:40],
            "municipio": fila["municipio"][:80],
            "departamento": fila["departamento"][:80],
            "activo": True,
            "busqueda": normalizar(
                f"{fila['nombre']} {nombre_ies} {fila['municipio']} {fila['snies']}"
            ),
        }
        campos = list(datos)
        programa = existentes.get(fila["snies"])
        if programa is None:
            nuevos.append(Programa(snies=fila["snies"], **datos))
        else:
            for campo, valor in datos.items():
                setattr(programa, campo, valor)
            actualizados.append(programa)
    Programa.objects.bulk_create(nuevos, batch_size=1000)
    if actualizados:
        Programa.objects.bulk_update(actualizados, campos, batch_size=1000)
    inactivos = (
        Programa.objects.exclude(snies="")
        .filter(activo=True)
        .exclude(snies__in=[f["snies"] for f in filas])
        .update(activo=False)
    )
    return Resultado(len(nuevos), len(actualizados), inactivos, len(instituciones))


# Cómo se escribe cada nivel al exportar, para que ``nivel_de`` lo reconozca al volver a cargarlo.
NIVEL_EN_LISTADO = {
    NivelFormacion.TECNICO: ("Formación técnica profesional", "Pregrado"),
    NivelFormacion.TECNOLOGO: ("Tecnológico", "Pregrado"),
    NivelFormacion.PROFESIONAL: ("Universitario", "Pregrado"),
    NivelFormacion.POSGRADO: ("Posgrado", "Posgrado"),
}


def exportar() -> bytes:
    """Excel con los programas que hoy se ofrecen, con las mismas columnas que se importan."""
    import openpyxl

    libro = openpyxl.Workbook(write_only=True)
    hoja = libro.create_sheet(HOJA)
    hoja.freeze_panes = "A2"
    for letra, ancho in zip("ABCDEFGHI", (50, 14, 60, 12, 30, 14, 18, 22, 26), strict=True):
        hoja.column_dimensions[letra].width = ancho
    hoja.append(list(COLUMNAS.values()))
    programas = (
        Programa.objects.filter(activo=True)
        .exclude(snies="")
        .select_related("institucion")
        .order_by("institucion__nombre_oficial", "nombre", "snies")
    )
    for p in programas.iterator():
        formacion, academico = NIVEL_EN_LISTADO[p.nivel]
        datos = {
            "institucion": p.institucion.nombre_oficial,
            "snies": int(p.snies) if p.snies.isdecimal() else p.snies,
            "nombre": p.nombre,
            "estado": "Activo",
            "nivel": formacion,
            "nivel_academico": academico,
            "modalidad": p.modalidad,
            "departamento": p.departamento,
            "municipio": p.municipio,
        }
        hoja.append([datos[campo] for campo in COLUMNAS])
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()
