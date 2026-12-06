"""Portal del beneficiario. Las pantallas completas se construyen en la entrega 5."""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from .permisos import persona_requerida


@persona_requerida
def inicio(request: HttpRequest) -> HttpResponse:
    postulaciones = request.persona.postulaciones.select_related("convocatoria").order_by(
        "-convocatoria__periodo"
    )
    return render(request, "portal/inicio.html", {"postulaciones": postulaciones})
