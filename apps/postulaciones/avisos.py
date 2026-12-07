"""Correos de aviso al estudiante cuando cambia el estado de su postulación.

El correo sale después de confirmar la transacción y por la cola de tareas: si el correo
falla, el cambio de estado no se deshace. Cada envío queda en la auditoría.
"""

from __future__ import annotations

import logging
import re

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse

from apps.nucleo.models import RegistroAuditoria

from .models import EstadoDocumento, EstadoPostulacion, Postulacion

logger = logging.getLogger(__name__)
P = EstadoPostulacion

ASUNTOS = {
    "presentada": "Recibimos su postulación FOEST {periodo}",
    "subsanacion": "FOEST {periodo}: debe corregir documentos",
    "subsanacion_por_vencer": "FOEST {periodo}: su plazo para corregir vence pronto",
    "correcciones_recibidas": "FOEST {periodo}: recibimos sus correcciones",
    "cumple": "FOEST {periodo}: su postulación cumple",
    "no_cumple": "FOEST {periodo}: resultado de su postulación",
    "caso_junta": "FOEST {periodo}: su postulación pasa a la Junta",
    "caso_dnp": "FOEST {periodo}: su postulación está en estudio",
    "extemporanea": "FOEST {periodo}: postulación fuera de plazo",
    "renuncia": "FOEST {periodo}: registramos su renuncia",
}


def evento_de(origen: str, destino: str) -> str | None:
    if destino == P.EN_REVISION:
        return "correcciones_recibidas" if origen == P.SUBSANACION else None
    evento = str(destino)
    return evento if evento in ASUNTOS else None


def programar(postulacion: Postulacion, origen: str, destino: str) -> None:
    """Deja el aviso listo para enviarse cuando la transacción se confirme."""
    evento = evento_de(origen, destino)
    if evento is None or postulacion.importada:
        return
    transaction.on_commit(lambda: encolar(postulacion.pk, evento))


def encolar(postulacion_id, evento: str) -> None:
    from .tasks import enviar_aviso

    try:
        enviar_aviso.delay(str(postulacion_id), evento)
    except Exception:  # noqa: BLE001 - sin cola (Redis caído): se intenta enviar ya
        logger.warning("Cola de tareas no disponible; el aviso se envía directamente")
        try:
            enviar(postulacion_id, evento)
        except Exception:  # noqa: BLE001 - el aviso nunca tumba el cambio de estado
            logger.exception("No se pudo enviar el aviso %s de %s", evento, postulacion_id)


def destinatario(postulacion: Postulacion) -> str:
    persona = postulacion.persona
    if persona.usuario_id:
        return persona.usuario.email
    contacto = persona.contactos.order_by("-actualizado_en").first()
    return contacto.correo_1 if contacto else ""


def enviar(postulacion_id, evento: str) -> bool:
    postulacion = Postulacion.objects.select_related(
        "persona__usuario", "convocatoria", "regimen"
    ).get(pk=postulacion_id)
    correo = destinatario(postulacion)
    if not correo:
        logger.warning("Postulación %s sin correo: no se envía %s", postulacion_id, evento)
        return False
    observados = postulacion.documentos.filter(estado=EstadoDocumento.SUBSANABLE).select_related(
        "requisito__tipo_documento"
    )
    rechazados = postulacion.documentos.filter(estado=EstadoDocumento.NO_CUMPLE).select_related(
        "requisito__tipo_documento"
    )
    limites = [d.fecha_limite_correccion for d in observados if d.fecha_limite_correccion]
    contexto = {
        "evento": evento,
        "postulacion": postulacion,
        "nombre": postulacion.persona.nombres.split(" ")[0].title(),
        "enlace": settings.SITIO_URL.rstrip("/")
        + reverse("portal:postulacion", args=[postulacion.pk]),
        "observados": observados,
        "rechazados": rechazados,
        "fecha_limite": min(limites) if limites else None,
    }
    texto = re.sub(r"\n{3,}", "\n\n", render_to_string("correos/aviso.txt", contexto).strip())
    html = render_to_string("correos/aviso.html", {**contexto, "texto": texto})
    mensaje = EmailMultiAlternatives(
        subject=ASUNTOS[evento].format(periodo=postulacion.convocatoria.periodo),
        body=texto,
        to=[correo],
    )
    mensaje.attach_alternative(html, "text/html")
    mensaje.send()
    RegistroAuditoria.objects.create(
        usuario=None,
        accion="aviso.enviado",
        objeto_tipo="postulaciones.Postulacion",
        objeto_id=str(postulacion.pk),
        despues={"evento": evento},
    )
    return True
