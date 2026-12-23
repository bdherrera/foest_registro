from collections.abc import Callable
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse

from apps.nucleo import roles

ROLES_GESTOR = (roles.REVISOR, roles.COORDINADOR)


def gestor_requerido(vista: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """Solo el personal que revisa: Revisor FOEST o Coordinador FOEST."""

    @login_required(login_url="gestor:entrar")
    @wraps(vista)
    def envoltura(request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        if not request.user.groups.filter(name__in=ROLES_GESTOR).exists():
            raise PermissionDenied
        return vista(request, *args, **kwargs)

    return envoltura


def es_coordinador(usuario) -> bool:
    return usuario.groups.filter(name=roles.COORDINADOR).exists()


def coordinador_requerido(vista: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """Solo el Coordinador FOEST."""

    @gestor_requerido
    @wraps(vista)
    def envoltura(request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        if not es_coordinador(request.user):
            raise PermissionDenied
        return vista(request, *args, **kwargs)

    return envoltura
