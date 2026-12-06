"""Acceso del beneficiario: solo a su propia persona y sus postulaciones."""

from collections.abc import Callable
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect


def persona_requerida(vista: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """Exige sesión de beneficiario con persona vinculada y la entrega como ``request.persona``."""

    @login_required(login_url="acceso:ingreso")
    @wraps(vista)
    def envoltura(request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        persona = getattr(request.user, "persona", None)
        if persona is None:
            return redirect("acceso:vincular")
        request.persona = persona
        return vista(request, *args, **kwargs)

    return envoltura
