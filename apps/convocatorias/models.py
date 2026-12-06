"""Convocatorias, cortes, regímenes y matriz de requisitos."""

import datetime

from django.db import models
from django.utils import timezone

from apps.nucleo.models import ModeloBase


class Tramite(models.TextChoices):
    PRIMERA_VEZ = "primera_vez", "Primera vez"
    RENOVACION = "renovacion", "Renovación"
    REINTEGRO = "reintegro", "Reintegro"


class TipoBeneficio(models.TextChoices):
    MATRICULA = "matricula", "Matrícula"
    TRANSPORTE = "transporte", "Transporte"
    SOSTENIMIENTO = "sostenimiento", "Sostenimiento"
    INVESTIGACION = "investigacion", "Investigación"
    MOVILIDAD = "movilidad", "Movilidad"
    INCENTIVO = "incentivo", "Incentivo"


class Regimen(ModeloBase):
    """Norma que rige una postulación. Se identifica por número de acuerdo."""

    codigo = models.CharField(max_length=20, unique=True, help_text="Ej.: 023/2025")
    nombre = models.CharField(max_length=200)
    vigente_desde = models.CharField(
        max_length=6, help_text="Primer periodo en que aplica a nuevos beneficiarios, ej.: 2026-1"
    )
    amparado_en_reintegro = models.BooleanField(
        default=True,
        help_text=(
            "Si un beneficiario de este régimen que vuelve tras un receso lo conserva por la "
            "transición. Si no, el reintegro toma el régimen vigente."
        ),
    )

    class Meta:
        verbose_name = "régimen"
        verbose_name_plural = "regímenes"
        ordering = ["vigente_desde"]

    def __str__(self) -> str:
        return f"Acuerdo {self.codigo}"


class EstadoConvocatoria(models.TextChoices):
    PREPARACION = "preparacion", "En preparación"
    ABIERTA = "abierta", "Abierta"
    CERRADA = "cerrada", "Cerrada"


class Convocatoria(ModeloBase):
    """Una por semestre."""

    periodo = models.CharField(max_length=6, unique=True, help_text="Ej.: 2026-1")
    fecha_apertura = models.DateField()
    fecha_cierre = models.DateField()
    estado = models.CharField(
        max_length=12, choices=EstadoConvocatoria.choices, default=EstadoConvocatoria.PREPARACION
    )
    dias_subsanacion = models.PositiveSmallIntegerField(
        default=5, help_text="Días hábiles para corregir un documento observado"
    )

    class Meta:
        ordering = ["-periodo"]

    def __str__(self) -> str:
        return f"Convocatoria {self.periodo}"

    def esta_abierta(self, hoy: datetime.date | None = None) -> bool:
        hoy = hoy or timezone.localdate()
        return (
            self.estado == EstadoConvocatoria.ABIERTA
            and self.fecha_apertura <= hoy <= self.fecha_cierre
        )


class Corte(ModeloBase):
    convocatoria = models.ForeignKey(Convocatoria, on_delete=models.CASCADE, related_name="cortes")
    numero = models.PositiveSmallIntegerField()
    fecha_limite = models.DateField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["convocatoria", "numero"], name="corte_unico")
        ]
        ordering = ["convocatoria", "numero"]

    def __str__(self) -> str:
        return f"{self.convocatoria.periodo} corte {self.numero}"


class TipoDocumento(ModeloBase):
    """Clase de soporte (diploma, pagaré, matrícula…)."""

    codigo = models.SlugField(max_length=40, unique=True)
    nombre = models.CharField(max_length=120)
    permanente = models.BooleanField(
        default=False, help_text="Se pide una sola vez (diploma, ICFES, escolaridad)"
    )
    vigencia_meses = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="Si tiene vigencia, se reutiliza mientras siga vigente"
    )
    es_identidad = models.BooleanField(
        default=False, help_text="Documento de identidad: se reutiliza salvo que haya cambiado"
    )

    class Meta:
        verbose_name = "tipo de documento"
        verbose_name_plural = "tipos de documento"
        ordering = ["nombre"]

    def __str__(self) -> str:
        return self.nombre


class Requisito(ModeloBase):
    """Fila de la matriz de requisitos: qué documento pide un régimen para un trámite."""

    regimen = models.ForeignKey(Regimen, on_delete=models.PROTECT, related_name="requisitos")
    tramite = models.CharField(max_length=12, choices=Tramite.choices)
    beneficio = models.CharField(
        max_length=15,
        choices=TipoBeneficio.choices,
        blank=True,
        help_text="Vacío: aplica a cualquier beneficio",
    )
    tipo_documento = models.ForeignKey(TipoDocumento, on_delete=models.PROTECT)
    obligatorio = models.BooleanField(default=True)
    condicion = models.CharField(
        max_length=200, blank=True, help_text="Explicación para el usuario"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["regimen", "tramite", "beneficio", "tipo_documento"],
                name="requisito_unico",
            )
        ]

    def __str__(self) -> str:
        return f"{self.regimen} · {self.get_tramite_display()} · {self.tipo_documento}"
