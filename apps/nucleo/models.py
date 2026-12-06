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


class ModeloBase(models.Model):
    """Campos comunes: llave UUID y fechas de creación y actualización."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class TipoDocumentoIdentidad(models.TextChoices):
    CC = "CC", "Cédula de ciudadanía"
    TI = "TI", "Tarjeta de identidad"
    CE = "CE", "Cédula de extranjería"
    PPT = "PPT", "Permiso por protección temporal"


class Persona(ModeloBase):
    """Estudiante o beneficiario. Puede existir sin usuario, como pasa con los históricos."""

    tipo_documento = models.CharField(max_length=3, choices=TipoDocumentoIdentidad.choices)
    numero_documento = models.CharField(max_length=20)
    nombres = models.CharField(max_length=120)
    apellidos = models.CharField(max_length=120)
    fecha_nacimiento = models.DateField(null=True, blank=True)
    fecha_expedicion = models.DateField("fecha de expedición del documento", null=True, blank=True)
    genero = models.CharField(max_length=20, blank=True)
    usuario = models.OneToOneField(
        Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="persona"
    )
    autorizacion_datos_version = models.CharField(
        "versión del texto de tratamiento de datos aceptado", max_length=20, blank=True
    )
    autorizacion_datos_fecha = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tipo_documento", "numero_documento"], name="persona_documento_unico"
            )
        ]

    def __str__(self) -> str:
        return f"{self.nombres} {self.apellidos}"


class DocumentoIdentidadHistorico(ModeloBase):
    """Guarda el paso de T.I. a C.C. (u otro cambio) sin perder la historia."""

    persona = models.ForeignKey(
        Persona, on_delete=models.CASCADE, related_name="documentos_previos"
    )
    tipo_documento = models.CharField(max_length=3, choices=TipoDocumentoIdentidad.choices)
    numero_documento = models.CharField(max_length=20)
    fecha_cambio = models.DateField()

    def __str__(self) -> str:
        return f"{self.tipo_documento} {self.numero_documento}"


class Contacto(ModeloBase):
    """Datos de contacto. Cada postulación apunta a la versión con la que se postuló."""

    persona = models.ForeignKey(Persona, on_delete=models.CASCADE, related_name="contactos")
    correo_1 = models.EmailField()
    correo_2 = models.EmailField(blank=True)
    celular_1 = models.CharField(max_length=15)
    celular_2 = models.CharField(max_length=15, blank=True)
    direccion = models.CharField(max_length=200)
    sector = models.CharField(max_length=100, blank=True)

    def __str__(self) -> str:
        return f"Contacto de {self.persona} ({self.creado_en:%Y-%m-%d})"


class RegistroAuditoria(models.Model):
    """Bitácora de solo inserción: cambios de estado, descargas y acciones sensibles."""

    id = models.BigAutoField(primary_key=True)
    fecha = models.DateTimeField(auto_now_add=True)
    usuario = models.ForeignKey(Usuario, null=True, on_delete=models.PROTECT, related_name="+")
    accion = models.CharField(max_length=60)
    objeto_tipo = models.CharField(max_length=60)
    objeto_id = models.CharField(max_length=40)
    antes = models.JSONField(default=dict, blank=True)
    despues = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["objeto_tipo", "objeto_id"])]

    def __str__(self) -> str:
        return f"{self.fecha:%Y-%m-%d %H:%M} {self.accion} {self.objeto_tipo}"

    def save(self, *args: object, **kwargs: object) -> None:
        if not self._state.adding:
            raise PermissionError("La auditoría no se modifica")
        super().save(*args, **kwargs)

    def delete(self, *args: object, **kwargs: object):  # type: ignore[override]
        raise PermissionError("La auditoría no se borra")


class CodigoAcceso(models.Model):
    """Código de un solo uso enviado al correo. Solo se guarda su huella."""

    id = models.BigAutoField(primary_key=True)
    correo = models.EmailField(db_index=True)
    huella = models.CharField(max_length=64)
    creado_en = models.DateTimeField(auto_now_add=True)
    expira_en = models.DateTimeField()
    intentos = models.PositiveSmallIntegerField(default=0)
    usado_en = models.DateTimeField(null=True, blank=True)
    anulado = models.BooleanField(default=False)

    class Meta:
        verbose_name = "código de acceso"
        verbose_name_plural = "códigos de acceso"

    def __str__(self) -> str:
        return f"Código para {self.correo} ({self.creado_en:%Y-%m-%d %H:%M})"
