from django.urls import path

from . import vistas_portal

app_name = "portal"

urlpatterns = [
    path("", vistas_portal.inicio, name="inicio"),
    path("mis-datos/", vistas_portal.mis_datos, name="mis_datos"),
    path("postulaciones/nueva/", vistas_portal.nueva, name="nueva"),
    path("postulaciones/<uuid:pk>/", vistas_portal.postulacion, name="postulacion"),
    path("postulaciones/<uuid:pk>/academicos/", vistas_portal.academicos, name="academicos"),
    path("postulaciones/<uuid:pk>/formulario.pdf", vistas_portal.formulario, name="formulario"),
    path("postulaciones/<uuid:pk>/resumen/", vistas_portal.resumen, name="resumen"),
    path("postulaciones/<uuid:pk>/enviar/", vistas_portal.enviar, name="enviar"),
    path("postulaciones/<uuid:pk>/radicado/", vistas_portal.radicado, name="radicado"),
    path("documentos/<uuid:pk>/cargar/", vistas_portal.cargar, name="cargar"),
    path("documentos/<uuid:pk>/reemplazar/", vistas_portal.reemplazar, name="reemplazar"),
    path("archivos/<uuid:pk>/", vistas_portal.ver_archivo, name="ver_archivo"),
]
