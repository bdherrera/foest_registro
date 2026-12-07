"""Recordatorios y cierre de subsanaciones vencidas (para cron si no hay Celery beat)."""

from django.core.management.base import BaseCommand

from apps.postulaciones.subsanacion import procesar


class Command(BaseCommand):
    help = "Envía recordatorios de subsanación y cierra como No cumple las que vencieron."

    def handle(self, *args, **opciones):
        cuenta = procesar()
        self.stdout.write(
            f"Cerradas: {cuenta['cerradas']}. Recordatorios: {cuenta['recordatorios']}."
        )
