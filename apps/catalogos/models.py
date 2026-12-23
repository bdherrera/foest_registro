"""Catálogos de referencia: instituciones y programas."""

import uuid

from django.conf import settings
from django.db import models

from apps.nucleo.models import ModeloBase


class Institucion(ModeloBase):
    nombre_oficial = models.CharField(max_length=200, unique=True)
    nit = models.CharField(max_length=20, blank=True)
    alias = models.JSONField(
        default=list, blank=True, help_text="Nombres alternos para el importador"
    )

    class Meta:
        verbose_name = "institución"
        verbose_name_plural = "instituciones"
        ordering = ["nombre_oficial"]

    def __str__(self) -> str:
        return self.nombre_oficial


class NivelFormacion(models.TextChoices):
    TECNICO = "tecnico", "Técnico"
    TECNOLOGO = "tecnologo", "Tecnólogo"
    PROFESIONAL = "profesional", "Profesional"
    POSGRADO = "posgrado", "Posgrado"


class Programa(ModeloBase):
    institucion = models.ForeignKey(Institucion, on_delete=models.PROTECT, related_name="programas")
    nombre = models.CharField(max_length=200)
    snies = models.CharField(max_length=20, blank=True)
    nivel = models.CharField(max_length=20, choices=NivelFormacion.choices)
    modalidad = models.CharField(max_length=40, blank=True)
    municipio = models.CharField("municipio donde se ofrece", max_length=80, blank=True)
    departamento = models.CharField(max_length=80, blank=True)
    activo = models.BooleanField(default=True)
    # Nombre, institución, municipio y SNIES en mayúsculas y sin tildes, para buscar.
    busqueda = models.TextField(blank=True, editable=False)

    class Meta:
        constraints = [
            # Un mismo nombre se ofrece en varias ciudades y modalidades: la llave es el SNIES.
            models.UniqueConstraint(
                fields=["snies"], condition=~models.Q(snies=""), name="programa_snies_unico"
            )
        ]
        indexes = [models.Index(fields=["nombre"])]
        ordering = ["nombre"]

    def __str__(self) -> str:
        return f"{self.nombre} ({self.institucion})"


class DestinoTransporte(ModeloBase):
    """Municipio de destino con el valor de un recorrido para un periodo."""

    nombre = models.CharField(max_length=100)
    valor_recorrido = models.DecimalField(max_digits=10, decimal_places=2)
    vigente_desde = models.CharField(max_length=6, help_text="Periodo, ej.: 2026-1")

    class Meta:
        verbose_name = "destino de transporte"
        verbose_name_plural = "destinos de transporte"
        constraints = [
            models.UniqueConstraint(fields=["nombre", "vigente_desde"], name="destino_por_periodo")
        ]
        ordering = ["nombre", "-vigente_desde"]

    def __str__(self) -> str:
        return f"{self.nombre} ({self.vigente_desde})"


class ParametroAnual(ModeloBase):
    """Salario mínimo del año, base de los topes en SMMLV y SMDLV."""

    anio = models.PositiveSmallIntegerField(unique=True)
    smmlv = models.DecimalField("SMMLV", max_digits=12, decimal_places=2)

    class Meta:
        verbose_name = "parámetro anual"
        verbose_name_plural = "parámetros anuales"
        ordering = ["-anio"]

    def __str__(self) -> str:
        return f"{self.anio}: SMMLV {self.smmlv}"

    @property
    def smdlv(self):
        return self.smmlv / 30


class Municipio(ModeloBase):
    """Municipios de Colombia (destino de transporte, residencia, etc.)."""

    nombre = models.CharField(max_length=100)
    departamento = models.CharField(max_length=100)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["nombre", "departamento"], name="municipio_unico")
        ]
        ordering = ["nombre", "departamento"]

    def __str__(self) -> str:
        if self.nombre == self.departamento:
            return self.nombre
        return f"{self.nombre} - {self.departamento}"


class EstadoCarga(models.TextChoices):
    EN_PROCESO = "en_proceso", "En proceso"
    LISTA = "lista", "Lista"
    FALLIDA = "fallida", "No se cargó"


def ruta_carga(_instancia: "CargaSnies", _nombre: str) -> str:
    return f"catalogos/snies/{uuid.uuid4()}.xlsx"


class CargaSnies(ModeloBase):
    """Listado del SNIES que subió el coordinador y su resultado.

    El archivo se borra al terminar: solo hace falta para que lo lea la tarea.
    """

    archivo = models.FileField(upload_to=ruta_carga, max_length=255, blank=True)
    nombre_original = models.CharField(max_length=255)
    estado = models.CharField(
        max_length=10, choices=EstadoCarga.choices, default=EstadoCarga.EN_PROCESO
    )
    mensaje = models.CharField(max_length=500, blank=True)
    subido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        verbose_name = "carga del SNIES"
        verbose_name_plural = "cargas del SNIES"
        ordering = ["-creado_en"]

    def __str__(self) -> str:
        return f"{self.nombre_original} ({self.get_estado_display()})"
