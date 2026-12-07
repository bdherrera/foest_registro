"""Plazos de subsanación: recordatorio dos días hábiles antes y cierre al vencer.

Se ejecuta una vez al día (Celery beat o el comando ``procesar_subsanaciones``).
"""

from __future__ import annotations

import datetime
import logging

from django.db.models import Max
from django.utils import timezone

from apps.nucleo.estados import TransicionNoPermitida

from . import avisos
from .estados import maquina_postulacion
from .models import EstadoDocumento, EstadoPostulacion, Postulacion
from .servicios import sumar_dias_habiles

logger = logging.getLogger(__name__)
DIAS_RECORDATORIO = 2


def procesar(hoy: datetime.date | None = None) -> dict[str, int]:
    hoy = hoy or timezone.localdate()
    aviso = sumar_dias_habiles(hoy, DIAS_RECORDATORIO)
    cuenta = {"cerradas": 0, "recordatorios": 0}
    pendientes = Postulacion.objects.filter(estado=EstadoPostulacion.SUBSANACION).annotate(
        limite=Max("documentos__fecha_limite_correccion")
    )
    for postulacion in pendientes:
        observados = postulacion.documentos.filter(estado=EstadoDocumento.SUBSANABLE)
        if not observados.exists() or postulacion.limite is None:
            continue
        if postulacion.limite < hoy:
            try:
                maquina_postulacion.transicionar(
                    postulacion,
                    EstadoPostulacion.NO_CUMPLE,
                    None,
                    comentario="Venció el plazo de subsanación",
                )
                cuenta["cerradas"] += 1
            except TransicionNoPermitida:
                logger.exception("No se pudo cerrar la subsanación de %s", postulacion.pk)
        elif postulacion.limite == aviso:
            avisos.encolar(postulacion.pk, "subsanacion_por_vencer")
            cuenta["recordatorios"] += 1
    return cuenta
