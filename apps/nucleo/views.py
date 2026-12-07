from django.db import connection
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from apps.convocatorias.models import Convocatoria, EstadoConvocatoria


@require_GET
def salud(request: HttpRequest) -> JsonResponse:
    """Chequeo de disponibilidad para el monitor y el proxy. No expone datos."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        base_de_datos = "ok"
    except Exception:  # noqa: BLE001
        base_de_datos = "error"
    estado = 200 if base_de_datos == "ok" else 503
    return JsonResponse(
        {"estado": "ok" if estado == 200 else "degradado", "base_de_datos": base_de_datos},
        status=estado,
    )


@require_GET
def inicio(request: HttpRequest) -> HttpResponse:
    """Portada pública: convocatoria abierta y botón de postulaciones para beneficiarios."""
    hoy = timezone.localdate()
    convocatoria = (
        Convocatoria.objects.filter(
            estado=EstadoConvocatoria.ABIERTA, fecha_apertura__lte=hoy, fecha_cierre__gte=hoy
        )
        .order_by("fecha_cierre")
        .first()
    )
    return render(request, "inicio.html", {"convocatoria": convocatoria})
