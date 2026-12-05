import pytest
from django.urls import reverse


@pytest.mark.django_db
def test_salud_responde_ok(client):
    respuesta = client.get(reverse("salud"))
    assert respuesta.status_code == 200
    assert respuesta.json() == {"estado": "ok", "base_de_datos": "ok"}


@pytest.mark.django_db
def test_salud_solo_acepta_get(client):
    assert client.post(reverse("salud")).status_code == 405
