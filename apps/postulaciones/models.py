"""Postulaciones, checklist de documentos, archivos y revisiones.

Los campos ``estado`` y ``resultado`` no son editables: solo los cambia el motor de estados
(``apps.postulaciones.estados``).
"""

import uuid
from decimal import Decimal
from pathlib import PurePath

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.catalogos.models import DestinoTransporte, Programa
from apps.convocatorias.models import (
    Convocatoria,
    Corte,
    Regimen,
    ReglaCalculo,
    Requisito,
    TipoBeneficio,
    TipoDocumento,
    Tramite,
)
from apps.nucleo.models import Contacto, ModeloBase, Persona


class EstadoPostulacion(models.TextChoices):
    BORRADOR = "borrador", "Borrador"
    PRESENTADA = "presentada", "Presentada"
    EN_REVISION = "en_revision", "En revisión"
    SUBSANACION = "subsanacion", "Subsanación"
    CASO_JUNTA = "caso_junta", "Caso junta"
    CASO_DNP = "caso_dnp", "Caso DNP"
    CUMPLE = "cumple", "Cumple"
    NO_CUMPLE = "no_cumple", "No cumple"
    RENUNCIA = "renuncia", "Renuncia"
    EXTEMPORANEA = "extemporanea", "Extemporánea"


class EstadoDocumento(models.TextChoices):
    PENDIENTE = "pendiente", "Pendiente"
    REUTILIZADO = "reutilizado", "Reutilizado"
    EN_REVISION = "en_revision", "En revisión"
    CUMPLE = "cumple", "Cumple"
    SUBSANABLE = "subsanable", "Subsanable"
    NO_CUMPLE = "no_cumple", "No cumple"


class ResultadoBeneficio(models.TextChoices):
    PENDIENTE = "pendiente", "Pendiente"
    APROBADO = "aprobado", "Aprobado"
    NO_APROBADO = "no_aprobado", "No aprobado"


class Postulacion(ModeloBase):
    persona = models.ForeignKey(Persona, on_delete=models.PROTECT, related_name="postulaciones")
    convocatoria = models.ForeignKey(
        Convocatoria, on_delete=models.PROTECT, related_name="postulaciones"
    )
    corte = models.ForeignKey(Corte, null=True, blank=True, on_delete=models.PROTECT)
    tramite = models.CharField(max_length=12, choices=Tramite.choices)
    regimen = models.ForeignKey(Regimen, on_delete=models.PROTECT)
    contacto = models.ForeignKey(Contacto, null=True, blank=True, on_delete=models.PROTECT)
    estado = models.CharField(
        max_length=12,
        choices=EstadoPostulacion.choices,
        default=EstadoPostulacion.BORRADOR,
        editable=False,
    )
    fecha_presentacion = models.DateTimeField(null=True, blank=True, editable=False)
    nota_beneficiario = models.TextField(blank=True, max_length=1000)
    importada = models.BooleanField(default=False, help_text="Viene de un Excel histórico")
    # Radicación: proceso de la Alcaldía; aquí solo se registra.
    numero_carpeta = models.CharField(max_length=20, blank=True)
    numero_radicado = models.CharField(max_length=40, blank=True)
    fecha_radicado = models.DateField(null=True, blank=True)
    recibido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        verbose_name = "postulación"
        verbose_name_plural = "postulaciones"
        constraints = [
            # Una sola postulación activa por convocatoria. Si no cumplió o renunció, puede
            # volver a postularse mientras la convocatoria siga abierta.
            models.UniqueConstraint(
                fields=["persona", "convocatoria"],
                condition=~models.Q(estado__in=["no_cumple", "renuncia"]),
                name="postulacion_activa_unica_por_convocatoria",
            )
        ]

    def __str__(self) -> str:
        return f"{self.persona} · {self.convocatoria.periodo}"

    @property
    def tiene_radicado(self) -> bool:
        return bool(self.numero_radicado and self.fecha_radicado)

    @property
    def codigo_formulario(self) -> str:
        """Código impreso en el formulario para firma; FOEST lo coteja con el escaneado."""
        return self.pk.hex[:10].upper()


class DatosAcademicos(ModeloBase):
    postulacion = models.OneToOneField(
        Postulacion, on_delete=models.CASCADE, related_name="datos_academicos"
    )
    programa = models.ForeignKey(Programa, null=True, blank=True, on_delete=models.PROTECT)
    programa_texto = models.CharField(
        max_length=200, blank=True, help_text="Si el programa no está en el catálogo"
    )
    semestre = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(12)]
    )
    promedio = models.DecimalField(
        max_digits=3,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("5"))],
    )
    materias_inscritas = models.PositiveSmallIntegerField(null=True, blank=True)
    materias_perdidas = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(materias_perdidas__lte=models.F("materias_inscritas"))
                | models.Q(materias_perdidas__isnull=True)
                | models.Q(materias_inscritas__isnull=True),
                name="perdidas_no_superan_inscritas",
            )
        ]


class BeneficioSolicitado(ModeloBase):
    postulacion = models.ForeignKey(
        Postulacion, on_delete=models.CASCADE, related_name="beneficios"
    )
    tipo = models.CharField(max_length=15, choices=TipoBeneficio.choices)
    porcentaje = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    valor_base = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    valor_aprobado = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    # Datos para el cálculo, tomados de los soportes validados.
    regla = models.ForeignKey(ReglaCalculo, null=True, blank=True, on_delete=models.PROTECT)
    valor_matricula = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    porcentaje_ies = models.DecimalField(
        "porcentaje de descuento de la institución",
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
    )
    destino = models.ForeignKey(DestinoTransporte, null=True, blank=True, on_delete=models.PROTECT)
    dias_semana = models.PositiveSmallIntegerField(null=True, blank=True)
    # Resultado del cálculo: no se edita a mano.
    valor_calculado = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True, editable=False
    )
    detalle_calculo = models.JSONField(default=dict, blank=True, editable=False)
    resultado = models.CharField(
        max_length=12,
        choices=ResultadoBeneficio.choices,
        default=ResultadoBeneficio.PENDIENTE,
        editable=False,
    )
    observacion = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["postulacion", "tipo"], name="beneficio_unico")
        ]


def ruta_archivo(instancia: "Archivo", nombre: str) -> str:
    """personas/<uuid persona>/<tipo>/<uuid>.<ext>. La ruta no lleva cédula ni nombre."""
    extension = PurePath(nombre).suffix.lower()
    tipo = instancia.tipo_documento.codigo
    return f"personas/{instancia.persona_id}/{tipo}/{uuid.uuid4()}{extension}"


class Archivo(ModeloBase):
    """Copia digital de un soporte. Pertenece a la persona y se reutiliza entre postulaciones."""

    persona = models.ForeignKey(Persona, on_delete=models.PROTECT, related_name="archivos")
    tipo_documento = models.ForeignKey(TipoDocumento, on_delete=models.PROTECT)
    archivo = models.FileField(upload_to=ruta_archivo, max_length=255)
    nombre_original = models.CharField(max_length=255)
    tipo_mime = models.CharField(max_length=100)
    tamano = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    version = models.PositiveSmallIntegerField(default=1)
    subido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-creado_en"]


class DocumentoRequerido(ModeloBase):
    """Ítem de la checklist de una postulación."""

    postulacion = models.ForeignKey(
        Postulacion, on_delete=models.CASCADE, related_name="documentos"
    )
    requisito = models.ForeignKey(Requisito, on_delete=models.PROTECT)
    archivo = models.ForeignKey(Archivo, null=True, blank=True, on_delete=models.PROTECT)
    estado = models.CharField(
        max_length=12,
        choices=EstadoDocumento.choices,
        default=EstadoDocumento.PENDIENTE,
        editable=False,
    )
    observacion = models.TextField(blank=True, editable=False)
    fecha_limite_correccion = models.DateField(null=True, blank=True, editable=False)

    class Meta:
        verbose_name = "documento requerido"
        verbose_name_plural = "documentos requeridos"
        constraints = [
            models.UniqueConstraint(
                fields=["postulacion", "requisito"], name="documento_requerido_unico"
            )
        ]


class RevisionDocumento(ModeloBase):
    """Historial de revisiones: cada revisión es una fila nueva."""

    documento = models.ForeignKey(
        DocumentoRequerido, on_delete=models.CASCADE, related_name="revisiones"
    )
    archivo = models.ForeignKey(Archivo, null=True, on_delete=models.PROTECT, related_name="+")
    revisor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    estado = models.CharField(max_length=12, choices=EstadoDocumento.choices)
    comentario = models.TextField(blank=True)

    class Meta:
        ordering = ["-creado_en"]
