from django.urls import path

from . import vistas_acceso

app_name = "acceso"

urlpatterns = [
    path("", vistas_acceso.ingreso, name="ingreso"),
    path("codigo/", vistas_acceso.codigo, name="codigo"),
    path("confirmar/", vistas_acceso.confirmar, name="confirmar"),
    path("vincular/", vistas_acceso.vincular, name="vincular"),
    path("salir/", vistas_acceso.salir, name="salir"),
]
