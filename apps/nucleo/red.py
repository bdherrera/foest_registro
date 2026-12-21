"""Dirección IP de quien hace la petición, también detrás de un proxy (Caddy o un túnel)."""

import ipaddress

from django.conf import settings
from django.http import HttpRequest


def ip_cliente(request: HttpRequest) -> str | None:
    """IP real del visitante.

    Detrás de un proxy, REMOTE_ADDR es la del proxy y todas las visitas parecerían venir del
    mismo equipo: los límites de intentos por red se compartirían entre todos. Con
    PROXIES_CONFIABLES = n se toma la n-ésima dirección desde la derecha de X-Forwarded-For,
    la que anotó el último proxy propio; lo que el visitante escriba a la izquierda se ignora.
    """
    remota = request.META.get("REMOTE_ADDR")
    saltos = settings.PROXIES_CONFIABLES
    if saltos <= 0:
        return remota
    reenviado = request.META.get("HTTP_X_FORWARDED_FOR", "")
    direcciones = [parte.strip() for parte in reenviado.split(",") if parte.strip()]
    if len(direcciones) < saltos:
        return remota
    candidata = direcciones[-saltos]
    try:
        ipaddress.ip_address(candidata)
    except ValueError:
        return remota
    return candidata
