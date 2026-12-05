"""Modelos del núcleo: usuario de la plataforma."""

import uuid

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models

from . import roles


class UsuarioManager(BaseUserManager["Usuario"]):
    use_in_migrations = True

    def _crear(self, email: str, password: str | None, **extra: object) -> "Usuario":
        if not email:
            raise ValueError("El correo es obligatorio")
        usuario = self.model(email=self.normalize_email(email).lower(), **extra)
        usuario.set_password(password)
        usuario.save(using=self._db)
        return usuario

    def create_user(self, email: str, password: str | None = None, **extra: object) -> "Usuario":
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._crear(email, password, **extra)

    def create_superuser(
        self, email: str, password: str | None = None, **extra: object
    ) -> "Usuario":
        extra["is_staff"] = True
        extra["is_superuser"] = True
        return self._crear(email, password, **extra)


class Usuario(AbstractUser):
    """Usuario que ingresa con su correo. El beneficiario y el personal FOEST usan este modelo."""

    username = None
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField("correo electrónico", unique=True)
    correo_verificado = models.BooleanField(default=False)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    objects = UsuarioManager()

    class Meta:
        verbose_name = "usuario"
        verbose_name_plural = "usuarios"

    def __str__(self) -> str:
        return self.email

    def tiene_rol(self, rol: str) -> bool:
        return self.groups.filter(name=rol).exists()

    @property
    def es_personal_foest(self) -> bool:
        return self.groups.filter(name__in=roles.PERSONAL_FOEST).exists()
