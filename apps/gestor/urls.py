from django.contrib.auth import views as auth_views
from django.urls import path

from . import vistas

app_name = "gestor"

urlpatterns = [
    path(
        "entrar/",
        auth_views.LoginView.as_view(
            template_name="gestor/entrar.html", next_page="gestor:bandeja"
        ),
        name="entrar",
    ),
    path("", vistas.bandeja, name="bandeja"),
    path("postulaciones/<uuid:pk>/", vistas.postulacion, name="postulacion"),
    path("postulaciones/<uuid:pk>/estado/", vistas.cambiar_estado, name="cambiar_estado"),
    path("postulaciones/<uuid:pk>/radicado/", vistas.radicado, name="radicado"),
    path("postulaciones/<uuid:pk>/tramite/", vistas.corregir_tramite, name="corregir_tramite"),
    path("documentos/<uuid:pk>/version/", vistas.version_documento, name="version_documento"),
    path("documentos/<uuid:pk>/revisar/", vistas.revisar, name="revisar"),
    path("archivos/<uuid:pk>/", vistas.ver_archivo, name="ver_archivo"),
    path("beneficios/<uuid:pk>/calcular/", vistas.calcular, name="calcular"),
]
