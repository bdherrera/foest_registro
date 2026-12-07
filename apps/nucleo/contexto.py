"""Datos comunes para todas las plantillas."""

from django.http import HttpRequest
from django.urls import reverse

from . import roles


def navegacion(request: HttpRequest) -> dict[str, str]:
    """Destino del botón "Postulaciones" del encabezado según quién está en sesión."""
    usuario = getattr(request, "user", None)
    if usuario is None or not usuario.is_authenticated:
        return {}
    if usuario.groups.filter(name__in=(roles.REVISOR, roles.COORDINADOR)).exists():
        return {"url_postulaciones": reverse("gestor:bandeja")}
    if usuario.groups.filter(name=roles.BENEFICIARIO).exists():
        return {
            "url_postulaciones": reverse("portal:inicio"),
            "url_mis_datos": reverse("portal:mis_datos"),
        }
    return {}
