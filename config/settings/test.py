"""Pruebas automáticas. Usa PostgreSQL si DATABASE_URL existe (CI); si no, SQLite en memoria."""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "clave-solo-para-pruebas")
os.environ.setdefault("DATABASE_URL", "sqlite://:memory:")

from .base import *

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
CELERY_TASK_ALWAYS_EAGER = True
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CLAMAV_HOST = ""  # las pruebas del antivirus usan un servidor falso
