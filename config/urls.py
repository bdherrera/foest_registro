from django.contrib import admin
from django.urls import include, path

from apps.nucleo.views import inicio, salud

urlpatterns = [
    path("", inicio, name="inicio"),
    path("admin/", admin.site.urls),
    path("salud/", salud, name="salud"),
    path("ingreso/", include("apps.nucleo.urls_acceso")),
    path("portal/", include("apps.postulaciones.urls_portal")),
    path("gestor/", include("apps.gestor.urls")),
]
