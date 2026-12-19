"""IP real del visitante detrás de Caddy o del túnel."""

import pytest
from django.test import RequestFactory, override_settings

from apps.nucleo.red import ip_cliente


def _peticion(remota="172.23.0.9", reenviado=None):
    extra = {"REMOTE_ADDR": remota}
    if reenviado is not None:
        extra["HTTP_X_FORWARDED_FOR"] = reenviado
    return RequestFactory().get("/", **extra)


@override_settings(PROXIES_CONFIABLES=0)
def test_sin_proxy_usa_remote_addr_e_ignora_el_encabezado():
    assert ip_cliente(_peticion(reenviado="203.0.113.7")) == "172.23.0.9"


@override_settings(PROXIES_CONFIABLES=1)
def test_detras_de_un_proxy_toma_la_ip_que_anoto_el_proxy():
    assert ip_cliente(_peticion(reenviado="203.0.113.7")) == "203.0.113.7"


@override_settings(PROXIES_CONFIABLES=1)
def test_lo_que_escribe_el_visitante_a_la_izquierda_no_cuenta():
    assert ip_cliente(_peticion(reenviado="1.2.3.4, 203.0.113.7")) == "203.0.113.7"


@override_settings(PROXIES_CONFIABLES=1)
def test_sin_encabezado_o_con_basura_vuelve_a_remote_addr():
    assert ip_cliente(_peticion()) == "172.23.0.9"
    assert ip_cliente(_peticion(reenviado="no-es-una-ip")) == "172.23.0.9"


@pytest.mark.django_db
@override_settings(PROXIES_CONFIABLES=1)
def test_dos_visitantes_tras_el_tunel_no_comparten_limite(client):
    from django.core.cache import cache

    cache.clear()
    url = "/ingreso/"
    for numero, ip in enumerate(["203.0.113.1", "203.0.113.2"]):
        respuesta = client.post(
            url,
            {
                "tipo_documento": "CC",
                "numero_documento": f"100000000{numero}",
                "correo": f"persona{numero}@ejemplo.com",
            },
            REMOTE_ADDR="172.23.0.9",
            HTTP_X_FORWARDED_FOR=ip,
        )
        assert respuesta.status_code == 302
    assert cache.get("acceso:ip:203.0.113.1") == 1
    assert cache.get("acceso:ip:203.0.113.2") == 1
