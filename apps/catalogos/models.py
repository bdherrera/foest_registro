"""Catálogos de referencia: instituciones y programas."""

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

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["institucion", "nombre", "nivel"], name="programa_unico_por_institucion"
            )
        ]
        ordering = ["nombre"]

    def __str__(self) -> str:
        return f"{self.nombre} ({self.institucion})"
