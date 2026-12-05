from django.contrib import admin
from django.urls import path

from apps.nucleo.views import salud

urlpatterns = [
    path("admin/", admin.site.urls),
    path("salud/", salud, name="salud"),
]
