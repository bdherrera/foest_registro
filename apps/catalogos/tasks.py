"""Tareas en segundo plano de los catálogos."""

from __future__ import annotations

import logging

from celery import shared_task

from . import snies
from .models import CargaSnies, EstadoCarga

logger = logging.getLogger(__name__)


@shared_task
def importar_snies(carga_id: str) -> str:
    """Importa el listado que subió el coordinador y deja el resultado en la carga."""
    carga = CargaSnies.objects.get(pk=carga_id)
    if carga.estado != EstadoCarga.EN_PROCESO:
        return carga.estado
    try:
        with carga.archivo.open("rb") as archivo:
            r = snies.importar(archivo)
    except snies.ListadoInvalido as error:
        carga.estado, carga.mensaje = EstadoCarga.FALLIDA, str(error)[:500]
    except Exception:  # la carga nunca debe quedar "en proceso" para siempre
        logger.exception("Falló la carga del SNIES %s", carga_id)
        carga.estado = EstadoCarga.FALLIDA
        carga.mensaje = "Ocurrió un error al procesar el archivo. No se cambió nada"
    else:
        carga.estado = EstadoCarga.LISTA
        carga.mensaje = (
            f"{r.nuevos} programas nuevos, {r.actualizados} actualizados y {r.inactivos} que ya "
            f"no se ofrecen. {r.instituciones} instituciones"
        )
    carga.save(update_fields=["estado", "mensaje", "actualizado_en"])
    try:
        carga.archivo.delete(save=True)
    except Exception:  # noqa: BLE001 - el resultado ya quedó guardado
        logger.exception("No se pudo borrar el archivo de la carga %s", carga_id)
    return carga.estado
