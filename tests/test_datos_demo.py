import pytest
from django.core.management import CommandError, call_command
from django.test import override_settings

from apps.postulaciones.models import EstadoPostulacion, Postulacion


@pytest.mark.django_db
def test_no_corre_sin_debug():
    with pytest.raises(CommandError):
        call_command("cargar_datos_demo")


@pytest.mark.django_db
@override_settings(DEBUG=True)
def test_carga_una_postulacion_lista_para_revisar_y_es_repetible():
    call_command("cargar_datos_demo")
    call_command("cargar_datos_demo")
    postulacion = Postulacion.objects.get()
    assert postulacion.estado == EstadoPostulacion.EN_REVISION
    assert postulacion.documentos.filter(archivo__isnull=False).count() == 9
