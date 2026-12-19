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

from apps.catalogos.models import DestinoTransporte, Municipio, Programa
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
            ),
            # Un número de radicado no se repite dentro de la convocatoria. Las bases históricas
            # importadas quedan por fuera: algunas traen el mismo número en dos filas.
            models.UniqueConstraint(
                fields=["convocatoria", "numero_radicado"],
                condition=models.Q(importada=False) & ~models.Q(numero_radicado=""),
                name="radicado_unico_por_convocatoria",
            ),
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


class NivelEstudio(models.TextChoices):
    TECNICO = "tecnico", "Técnico"
    TECNOLOGICO = "tecnologico", "Tecnológico"
    PREGRADO = "pregrado", "Pregrado"
    POSGRADO = "posgrado", "Posgrado"


class ModalidadEstudio(models.TextChoices):
    PRESENCIAL = "presencial", "Presencial"
    VIRTUAL = "virtual", "Virtual"
    SEMIPRESENCIAL = "semipresencial", "Semipresencial"
    DISTANCIA = "distancia", "Distancia"


class HorarioEstudio(models.TextChoices):
    DIURNO = "diurno", "Diurno"
    NOCTURNO = "nocturno", "Nocturno"
    MIXTO = "mixto", "Mixto"


class DatosAcademicos(ModeloBase):
    postulacion = models.OneToOneField(
        Postulacion, on_delete=models.CASCADE, related_name="datos_academicos"
    )
    programa = models.ForeignKey(Programa, null=True, blank=True, on_delete=models.PROTECT)
    institucion_texto = models.CharField(
        "institución", max_length=200, blank=True, help_text="Institución de educación superior"
    )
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
    materias_aprobadas = models.PositiveSmallIntegerField(null=True, blank=True)
    materias_perdidas = models.PositiveSmallIntegerField(null=True, blank=True)
    # Información del programa (GE-F041, sección "Programa de educación superior").
    ciudad = models.CharField(max_length=80, blank=True)
    sede = models.CharField(max_length=80, blank=True)
    nivel = models.CharField(max_length=12, choices=NivelEstudio.choices, blank=True)
    modalidad = models.CharField(max_length=15, choices=ModalidadEstudio.choices, blank=True)
    horario = models.CharField(max_length=10, choices=HorarioEstudio.choices, blank=True)
    snies = models.CharField("registro SNIES", max_length=20, blank=True)
    continua_mismo_programa = models.BooleanField(
        "continúa con el mismo programa e institución", null=True, blank=True
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(materias_perdidas__lte=models.F("materias_inscritas"))
                | models.Q(materias_perdidas__isnull=True)
                | models.Q(materias_inscritas__isnull=True),
                name="perdidas_no_superan_inscritas",
            )
        ]


class ModalidadBeneficio(models.TextChoices):
    """Incentivo especial o línea estratégica que el estudiante marca en el GE-F041."""

    S11 = "s11", "Incentivo a los mejores puntajes ICFES Saber 11"
    EXCELENCIA = "ea", "Incentivo a la excelencia académica"
    DEPORTISTA = "dep", "Incentivo al mejor deportista"
    CULTURA = "cul", "Incentivo a la cultura"
    SUPERACION = "sup", "Incentivo a la superación"
    LINEA_1 = "linea_1", "Línea 1: auxilio 100 % por convenio"
    LINEA_2 = "linea_2", "Línea 2: pacto entre tres"
    LINEA_3 = "linea_3", "Línea 3: pacto entre cuatro"
    LINEA_4 = "linea_4", "Línea 4: pacto especial"
    LINEA_5 = "linea_5", "Línea 5: igualdad asertiva"
    LINEA_6 = "linea_6", "Línea 6: posgrados"


INCENTIVOS_ESPECIALES = ("s11", "ea", "dep", "cul", "sup")

# Cada estudiante puede pedir máximo dos beneficios: el incentivo o la línea cuenta como uno y
# cada subsidio o apoyo marcado cuenta como uno.
MAXIMO_BENEFICIOS = 2
MENSAJE_MAXIMO = (
    "Puede pedir máximo dos beneficios: un incentivo o línea y un subsidio, o dos subsidios."
)

# Explicación corta de cada opción (Acuerdo 023 de 2025). Se pinta en el formulario; la clave es
# el valor de ``ModalidadBeneficio`` o el tipo del subsidio o apoyo.
AYUDA_BENEFICIOS = {
    "s11": (
        "Para los mejores puntajes del ICFES Saber 11 de los colegios de Tocancipá (5 de "
        "colegios oficiales y 1 de no oficiales). Hasta 6 SMMLV por semestre. Pide certificado "
        "de la Secretaría de Educación y del colegio."
    ),
    "ea": (
        "Para el mejor promedio de grado 11 de cada colegio del municipio. Cubre la matrícula "
        "hasta 6 SMMLV. Pide el certificado de mejor promedio del colegio."
    ),
    "dep": (
        "Uno al año, elegido por el Instituto Municipal de Recreación y Deporte (IMRDT). "
        "Hasta 6 SMMLV por semestre. Pide certificado y acta del IMRDT."
    ),
    "cul": (
        "Uno al año, elegido por el Consejo Municipal de Cultura. Cubre la matrícula hasta "
        "6 SMMLV. Pide certificado y acta del Consejo."
    ),
    "sup": (
        "Para estudiantes con discapacidad, hasta 6 al año. Cubre la matrícula hasta 6 SMMLV. "
        "Pide certificación médica o de Desarrollo Social."
    ),
    "linea_1": (
        "Paga el 100 % de la matrícula cuando la institución tiene convenio con el municipio "
        "para esta línea."
    ),
    "linea_2": (
        "FOEST paga el 30 % de la matrícula, hasta 6 SMMLV, en cualquier institución con "
        "registro SNIES."
    ),
    "linea_3": (
        "FOEST aporta el mismo porcentaje que descuenta la institución en convenio, hasta el 25 %."
    ),
    "linea_4": (
        "Para casos que no encajan en otra línea. Hasta el 30 % cuando la matrícula no supera "
        "6 SMMLV."
    ),
    "linea_5": (
        "Para bachilleres que estudiaron en municipios aledaños. 30 %, hasta 6 SMMLV. Pide el "
        "certificado de escolaridad."
    ),
    "linea_6": (
        "Única opción para posgrado. 15 % de la matrícula, hasta 6 SMMLV (hasta 30 % con "
        "convenios vigentes)."
    ),
    "transporte": (
        "Ayuda para el desplazamiento a clases, hasta 6 SMDLV al mes, según días de clase y "
        "destino. No aplica a posgrado. Pide el horario de clases certificado."
    ),
    "sostenimiento": (
        "Para quien estudia fuera de Cundinamarca o en el exterior. Hasta 12 SMDLV al mes. "
        "Pide presupuesto y soportes."
    ),
    "movilidad": (
        "Para pasantías, intercambios o eventos académicos: hasta 5 SMMLV nacional o 10 SMMLV "
        "internacional. Lo aprueba la Junta. Pide presupuesto y check-in."
    ),
    "investigacion": (
        "Una sola vez, hasta 10 SMMLV, para un proyecto de investigación aprobado por la "
        "Junta. Pide carta de intención y anteproyecto."
    ),
}


class BeneficioSolicitado(ModeloBase):
    postulacion = models.ForeignKey(
        Postulacion, on_delete=models.CASCADE, related_name="beneficios"
    )
    tipo = models.CharField(max_length=15, choices=TipoBeneficio.choices)
    modalidad = models.CharField(
        max_length=10,
        choices=ModalidadBeneficio.choices,
        blank=True,
        help_text="Incentivo especial o línea estratégica",
    )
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
        constraints = [
            models.UniqueConstraint(
                fields=["persona", "tipo_documento", "version"], name="archivo_version_unica"
            )
        ]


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


# --- Formulario de solicitud GE-F041 ---------------------------------------------------------


class EstadoCivil(models.TextChoices):
    SOLTERO = "soltero", "Soltero(a)"
    CASADO = "casado", "Casado(a)"
    UNION_LIBRE = "union_libre", "Unión libre"
    SEPARADO = "separado", "Separado(a) o divorciado(a)"
    VIUDO = "viudo", "Viudo(a)"


class AfiliacionEps(models.TextChoices):
    BENEFICIARIO = "beneficiario", "Beneficiario"
    COTIZANTE = "cotizante", "Cotizante"
    SUBSIDIADO = "subsidiado", "Subsidiado"


class TipoVivienda(models.TextChoices):
    PROPIA = "propia", "Propia"
    FAMILIAR = "familiar", "Familiar"
    ARRENDADA = "arrendada", "Arrendada"


class SectorLaboral(models.TextChoices):
    PUBLICO = "publico", "Público"
    PRIVADO = "privado", "Privado"


GRUPOS_POBLACIONALES = [
    ("victima", "Víctima del conflicto"),
    ("lgbti", "LGBTI"),
    ("afro", "Afrodescendiente"),
    ("discapacidad", "Persona con discapacidad"),
    ("indigena", "Indígena"),
    ("otro", "Otro"),
]
# EPS vigentes según el listado de EAPB del Ministerio de Salud (junio de 2025). Se guarda el
# nombre tal cual, así que para actualizar la lista basta con editarla aquí.
EPS_VIGENTES = [
    "Aliansalud EPS",
    "Anas Wayuu EPSI",
    "Asmet Salud",
    "Asociación Indígena del Cauca EPSI (AIC)",
    "Cajacopi Atlántico",
    "Capital Salud EPS-S",
    "Capresoca",
    "Comfachocó",
    "Comfaoriente",
    "Comfenalco Valle",
    "Compensar EPS",
    "Coosalud EPS",
    "Dusakawi EPSI",
    "Emssanar",
    "EPM (Empresas Públicas de Medellín)",
    "EPS Familiar de Colombia",
    "EPS Sanitas",
    "EPS Sura",
    "Famisanar",
    "Fondo de Pasivo Social de Ferrocarriles Nacionales",
    "Mallamas EPSI",
    "Mutual Ser",
    "Nueva EPS",
    "Pijaos Salud EPSI",
    "Salud Mía",
    "Salud Total EPS",
    "Savia Salud EPS",
    "SOS (Servicio Occidental de Salud)",
]
EPS_REGIMEN_ESPECIAL = (
    "Régimen especial o de excepción (Magisterio, Fuerzas Militares, Policía, Ecopetrol, "
    "universidades)"
)
EPS_NINGUNA = "No estoy afiliado a ninguna EPS"

# SISBÉN IV: cada grupo tiene subgrupos numerados del 1 al máximo indicado.
SUBGRUPOS_SISBEN = {"A": 5, "B": 7, "C": 18, "D": 21}

# Ayuda que se muestra con un "?" junto a la etiqueta del campo.
AYUDA_CAMPOS = {
    "sisben_categoria": (
        "Es el grupo del SISBÉN IV: una letra y un número. A1 a A5 es pobreza extrema, B1 a B7 "
        "pobreza moderada, C1 a C18 población vulnerable y D1 a D21 población no pobre ni "
        "vulnerable. Consúltelo en www.sisben.gov.co, opción Consulta tu grupo, con su tipo y "
        "número de documento; ahí mismo descarga el certificado que debe cargar. Si no aparece, "
        "pida la encuesta en la oficina del SISBÉN de la Alcaldía."
    ),
    "sisben_fecha_encuesta": (
        "Es la fecha de la última encuesta del SISBÉN. Aparece en la misma consulta de "
        "www.sisben.gov.co, junto a su grupo."
    ),
}

OTROS_APOYOS = [
    ("ninguno", "Ninguno"),
    ("matricula_cero", "Matrícula Cero"),
    ("beca", "Beca universitaria"),
    ("otro_fondo", "Otro fondo de educación superior"),
    ("credito_condonable", "Crédito condonable"),
    ("otro", "Otro"),
]
DIAS_SEMANA = [
    ("lunes", "Lunes"),
    ("martes", "Martes"),
    ("miercoles", "Miércoles"),
    ("jueves", "Jueves"),
    ("viernes", "Viernes"),
    ("sabado", "Sábado"),
    ("domingo", "Domingo"),
]
# Texto oficial del GE-F041 v3 (noviembre de 2025), hoja "Declaraciones y chequeo".
DECLARACIONES = [
    "Declaro, de manera libre y voluntaria, que la información registrada en el presente "
    "formulario es verídica. Autorizo a la Alcaldía Municipal de Tocancipá y al FOEST a verificar, "
    "usar y almacenar mis datos personales conforme a la Ley 1581 de 2012 y demás normas "
    "aplicables en materia de protección de datos.",
    "Autorizo a la Alcaldía Municipal de Tocancipá y al FOEST para notificarme, a través de "
    "correo electrónico, cualquier actuación administrativa relacionada con el presente proceso, "
    "así como demás comunicaciones derivadas de mi condición de beneficiario.",
    "Reconozco que cualquier error, inconsistencia, omisión o falsedad en los campos de "
    "matrícula, transporte, renovación o declaraciones puede generar la anulación inmediata de "
    "mi solicitud. Soy consciente de que la información aquí reportada se entiende entregada "
    "bajo la gravedad de juramento. En caso de comprobarse adulteración o falsedad documental, "
    "acepto la suspensión inmediata de mi proceso y las demás consecuencias legales a que haya "
    "lugar.",
    "Acepto los términos y condiciones establecidos por el FOEST para el acceso, permanencia y "
    "continuidad de los beneficios otorgados, así como las obligaciones contempladas en el "
    "Acuerdo 023 de 2025, sus modificaciones y su decreto reglamentario.",
    "En caso de incumplir dichas obligaciones, autorizo a la Alcaldía Municipal de Tocancipá a "
    "reportar mi información personal a las centrales de riesgo, de conformidad con la "
    "normatividad vigente.",
    "Me comprometo, en caso de renuncia al beneficio, a informar formalmente al FOEST dentro de "
    "los quince (15) días hábiles siguientes a la radicación de la presente documentación.",
]


class FormularioSolicitud(ModeloBase):
    """Campos del formulario GE-F041 que no están en Persona, Contacto ni DatosAcademicos.

    Uno por postulación: los datos cambian de un semestre a otro (SISBÉN, trabajo, hogar). Al
    iniciar una postulación nueva se precarga con la anterior de la misma persona.
    """

    postulacion = models.OneToOneField(
        Postulacion, on_delete=models.CASCADE, related_name="formulario"
    )
    # Datos del estudiante
    lugar_expedicion = models.CharField("documento expedido en", max_length=80, blank=True)
    estado_civil = models.CharField(max_length=12, choices=EstadoCivil.choices, blank=True)
    eps = models.CharField("EPS", max_length=80, blank=True)
    afiliacion_eps = models.CharField(
        "afiliación a la EPS", max_length=12, choices=AfiliacionEps.choices, blank=True
    )
    sisben_categoria = models.CharField("categoría del SISBÉN", max_length=10, blank=True)
    sisben_fecha_encuesta = models.DateField(
        "fecha de la encuesta vigente del SISBÉN", null=True, blank=True
    )
    # Dato sensible (Ley 1581, art. 5): opcional y con autorización expresa.
    grupos_poblacionales = models.JSONField(default=list, blank=True)
    grupo_otro = models.CharField("otro grupo, ¿cuál?", max_length=80, blank=True)
    autoriza_datos_sensibles = models.BooleanField(default=False)
    otros_apoyos = models.JSONField(
        "otros subsidios, incentivos o apoyos que recibe", default=list, blank=True
    )
    otro_apoyo_cual = models.CharField("otro apoyo, ¿cuál?", max_length=120, blank=True)
    # Información laboral
    trabaja = models.BooleanField("¿trabaja actualmente?", null=True, blank=True)
    sector_laboral = models.CharField(max_length=10, choices=SectorLaboral.choices, blank=True)
    empresa = models.CharField("nombre de la empresa", max_length=120, blank=True)
    cargo = models.CharField(max_length=80, blank=True)
    # Hogar
    vivienda = models.CharField(
        "la vivienda donde vive es", max_length=10, choices=TipoVivienda.choices, blank=True
    )
    tiempo_vivienda = models.CharField(
        "¿cuánto tiempo lleva viviendo allí?", max_length=40, blank=True
    )
    estrato = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(6)]
    )
    personas_a_cargo = models.PositiveSmallIntegerField(
        "personas a cargo", null=True, blank=True, validators=[MaxValueValidator(30)]
    )
    personas_hogar = models.PositiveSmallIntegerField(
        "personas en el núcleo familiar",
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(30)],
    )
    # Contacto familiar de emergencia
    emergencia_nombre = models.CharField("nombre", max_length=120, blank=True)
    emergencia_cedula = models.CharField("cédula", max_length=20, blank=True)
    emergencia_telefono = models.CharField("teléfono", max_length=15, blank=True)
    emergencia_ocupacion = models.CharField("ocupación", max_length=80, blank=True)
    emergencia_parentesco = models.CharField("parentesco", max_length=40, blank=True)
    emergencia_correo = models.EmailField("correo electrónico", blank=True)
    emergencia_direccion = models.CharField("dirección", max_length=200, blank=True)
    # Educación media (solo primera vez)
    colegio = models.CharField("institución de educación media", max_length=150, blank=True)
    fecha_grado = models.DateField("fecha de graduación", null=True, blank=True)
    icfes_puntaje = models.PositiveSmallIntegerField(
        "puntaje ICFES Saber 11", null=True, blank=True, validators=[MaxValueValidator(500)]
    )
    icfes_anio = models.PositiveSmallIntegerField(
        "año de presentación",
        null=True,
        blank=True,
        validators=[MinValueValidator(1980), MaxValueValidator(2100)],
    )
    promedio_once = models.DecimalField(
        "promedio de grado once",
        max_digits=4,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
    )
    puesto_once = models.PositiveSmallIntegerField("puesto en grado once", null=True, blank=True)
    # Matrícula y transporte
    valor_matricula = models.DecimalField(
        "valor ordinario de la matrícula",
        max_digits=12,
        decimal_places=0,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    dias_clase = models.JSONField("días de clase", default=list, blank=True)
    ciudad_destino = models.ForeignKey(
        Municipio,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="destino (ciudad o municipio)",
    )
    # Tarifa con la que se calcula el transporte: se asigna sola si el municipio la tiene;
    # si no, la elige el gestor al revisar.
    destino = models.ForeignKey(
        DestinoTransporte,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        verbose_name="tarifa de transporte",
    )
    nequi = models.CharField("celular con cuenta Nequi", max_length=15, blank=True)
    # Declaraciones 1 a 6 del formulario: todas obligatorias para enviar.
    declaraciones = models.JSONField(default=list, blank=True)

    class Meta:
        verbose_name = "formulario de solicitud (GE-F041)"
        verbose_name_plural = "formularios de solicitud (GE-F041)"
