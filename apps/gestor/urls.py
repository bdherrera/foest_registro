from django.contrib.auth import views as auth_views
from django.urls import path

from . import vistas, vistas_catalogo, vistas_documentos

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
    path("catalogo/", vistas_catalogo.catalogo, name="catalogo"),
    path("catalogo/descargar/", vistas_catalogo.descargar, name="descargar_catalogo"),
    path("catalogo/cargar/", vistas_catalogo.cargar, name="cargar_catalogo"),
    path("exportar/", vistas.exportar, name="exportar"),
    path("postulaciones/<uuid:pk>/", vistas.postulacion, name="postulacion"),
    path("postulaciones/<uuid:pk>/estado/", vistas.cambiar_estado, name="cambiar_estado"),
    path("postulaciones/<uuid:pk>/tramite/", vistas.corregir_tramite, name="corregir_tramite"),
    path("documentos/", vistas_documentos.documentos, name="documentos"),
    path("documentos/<uuid:pk>/version/", vistas.version_documento, name="version_documento"),
    path("documentos/<uuid:pk>/revisar/", vistas.revisar, name="revisar"),
    path("archivos/<uuid:pk>/", vistas.ver_archivo, name="ver_archivo"),
    path("beneficios/<uuid:pk>/calcular/", vistas.calcular, name="calcular"),
]
