from django.db import connection
from django.http import HttpRequest, JsonResponse
from django.views.decorators.http import require_GET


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
