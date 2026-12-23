"""Carga instituciones y programas de educación superior desde el listado del SNIES.

Uso:
    python manage.py importar_programas datos/Programas.xlsx

El coordinador puede hacer lo mismo desde el gestor (Catálogo SNIES).
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.catalogos import snies


class Command(BaseCommand):
    help = "Importa instituciones y programas del SNIES."

    def add_arguments(self, parser):
        parser.add_argument("archivo")
        parser.add_argument(
            "--forzar",
            action="store_true",
            help="Carga aunque el listado traiga muchos menos programas que los actuales",
        )

    def handle(self, *args, **opciones):
        try:
            r = snies.importar(opciones["archivo"], forzar=opciones["forzar"])
        except snies.ListadoInvalido as error:
            raise CommandError(str(error)) from error
        self.stdout.write(
            self.style.SUCCESS(
                f"Programas nuevos {r.nuevos}, actualizados {r.actualizados}, "
                f"marcados inactivos {r.inactivos}. Instituciones {r.instituciones}."
            )
        )
