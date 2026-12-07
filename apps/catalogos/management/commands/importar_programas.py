"""Carga instituciones y programas de educación superior desde el listado del SNIES.

Uso:
    python manage.py importar_programas datos/Programas.xlsx

Lee la hoja "Programas" (exportación del SNIES). Solo programas activos. Se puede repetir:
actualiza por código SNIES y nunca borra (los programas que salen del listado se marcan
inactivos para que no se ofrezcan en el formulario, sin romper postulaciones antiguas).
"""

from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.catalogos.models import Institucion, NivelFormacion, Programa
from apps.postulaciones.importador import normalizar, texto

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


class Command(BaseCommand):
    help = "Importa instituciones y programas del SNIES (hoja Programas)."

    def add_arguments(self, parser):
        parser.add_argument("archivo")
        parser.add_argument("--hoja", default="Programas")

    def handle(self, *args, **opciones):
        import openpyxl

        ruta = Path(opciones["archivo"])
        try:
            libro = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
            hoja = libro[opciones["hoja"]]
        except (OSError, KeyError, ValueError) as error:
            raise CommandError(f"No se pudo leer {ruta.name}: {error}") from error
        filas = hoja.iter_rows(values_only=True)
        encabezados = [normalizar(e).replace("_", " ") for e in next(filas)]
        try:
            indice = {campo: encabezados.index(col) for campo, col in COLUMNAS.items()}
        except ValueError as error:
            raise CommandError(f"Falta una columna del SNIES: {error}") from error

        instituciones = {i.nombre_oficial: i for i in Institucion.objects.all()}
        existentes = {p.snies: p for p in Programa.objects.exclude(snies="")}
        vistos: set[str] = set()
        nuevos, actualizados = [], []
        for valores in filas:
            fila = {c: texto(valores[i]) if i < len(valores) else "" for c, i in indice.items()}
            snies = fila["snies"]
            if not snies or not fila["nombre"] or normalizar(fila["estado"]) != "ACTIVO":
                continue
            vistos.add(snies)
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
                    f"{fila['nombre']} {nombre_ies} {fila['municipio']} {snies}"
                ),
            }
            programa = existentes.get(snies)
            if programa is None:
                nuevos.append(Programa(snies=snies, **datos))
            else:
                for campo, valor in datos.items():
                    setattr(programa, campo, valor)
                actualizados.append(programa)
        libro.close()
        with transaction.atomic():
            Programa.objects.bulk_create(nuevos, batch_size=1000)
            Programa.objects.bulk_update(
                actualizados, [*datos.keys()] if actualizados else ["activo"], batch_size=1000
            )
            inactivos = (
                Programa.objects.exclude(snies="").exclude(snies__in=vistos).update(activo=False)
            )
        self.stdout.write(
            self.style.SUCCESS(
                f"Programas nuevos {len(nuevos)}, actualizados {len(actualizados)}, "
                f"marcados inactivos {inactivos}. Instituciones {len(instituciones)}."
            )
        )
