"""Tareas en segundo plano: avisos por correo y cierre de subsanaciones vencidas."""

from __future__ import annotations

from celery import shared_task

from . import avisos, subsanacion


@shared_task(autoretry_for=(OSError,), retry_backoff=60, max_retries=5)
def enviar_aviso(postulacion_id: str, evento: str) -> bool:
    return avisos.enviar(postulacion_id, evento)


@shared_task
def procesar_subsanaciones() -> dict[str, int]:
    return subsanacion.procesar()
