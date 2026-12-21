"""Producción. Toda la configuración sensible llega por variables de entorno."""

from django.core.exceptions import ImproperlyConfigured

from .base import *

if not CLAMAV_HOST:
    raise ImproperlyConfigured(
        "En producción CLAMAV_HOST es obligatorio: todo soporte pasa por antivirus"
    )

DEBUG = False

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# Siempre hay un proxy propio delante (Caddy o el túnel): la IP real va en X-Forwarded-For.
PROXIES_CONFIABLES = env.int("PROXIES_CONFIABLES", default=1)
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 60 * 60 * 24 * 365
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
