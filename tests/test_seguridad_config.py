"""La configuración de producción debe mantener los controles de seguridad del diseño."""

import importlib

import pytest


@pytest.fixture
def prod(monkeypatch):
    monkeypatch.setenv("DJANGO_SECRET_KEY", "x")
    monkeypatch.setenv("DATABASE_URL", "sqlite://:memory:")
    return importlib.import_module("config.settings.prod")


def test_produccion_sin_debug_y_con_https(prod):
    assert prod.DEBUG is False
    assert prod.SECURE_SSL_REDIRECT is True
    assert prod.SESSION_COOKIE_SECURE is True
    assert prod.CSRF_COOKIE_SECURE is True
    assert prod.SECURE_HSTS_SECONDS >= 31536000


def test_archivos_privados_con_enlaces_de_corta_duracion(prod):
    opciones = prod.STORAGES["default"]["OPTIONS"]
    assert opciones["default_acl"] == "private"
    assert opciones["querystring_auth"] is True
    assert opciones["querystring_expire"] <= 300
    assert opciones["file_overwrite"] is False
