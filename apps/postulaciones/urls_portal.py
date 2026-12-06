from django.urls import path

from . import vistas_portal

app_name = "portal"

urlpatterns = [
    path("", vistas_portal.inicio, name="inicio"),
]
