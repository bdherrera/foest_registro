"""Opciones fijas del formulario de solicitud, como enumeraciones.

Aquí viven las listas que antes estaban escritas dentro de los modelos y formularios. Para
agregar, quitar o renombrar una opción se cambia solo este archivo. Los valores (lo que se
guarda en la base de datos) no deben cambiar una vez haya datos; la etiqueta sí.
"""

from __future__ import annotations

import enum

from django.db import models

from apps.convocatorias.models import TipoBeneficio

# Cada estudiante puede pedir máximo dos beneficios: el incentivo o la línea cuenta como uno y
# cada subsidio o apoyo marcado cuenta como uno.
MAXIMO_BENEFICIOS = 2


# Subsidios y apoyos del FOEST que se piden aparte del incentivo o la línea.
OTROS_SUBSIDIOS = [
    (TipoBeneficio.TRANSPORTE, "Subsidio de transporte (ST)"),
    (TipoBeneficio.SOSTENIMIENTO, "Apoyo de sostenimiento (AS)"),
    (TipoBeneficio.MOVILIDAD, "Apoyo a la movilidad nacional e internacional (AM)"),
    (TipoBeneficio.INVESTIGACION, "Apoyo a la investigación (AI)"),
]
CON_GIRO = (TipoBeneficio.TRANSPORTE, TipoBeneficio.SOSTENIMIENTO, TipoBeneficio.MOVILIDAD)


class GrupoPoblacional(models.TextChoices):
    NINGUNO = "ninguno", "Ninguno"
    NO_RESPONDE = "no_responde", "Prefiero no responder"
    VICTIMA = "victima", "Víctima del conflicto"
    LGBTI = "lgbti", "LGBTI"
    AFRO = "afro", "Afrodescendiente"
    DISCAPACIDAD = "discapacidad", "Persona con discapacidad"
    INDIGENA = "indigena", "Indígena"
    OTRO = "otro", "Otro"

    @classmethod
    def sensibles(cls, grupos) -> list[str]:
        """Los grupos marcados que son dato sensible (todos menos Ninguno y No responde)."""
        return [g for g in grupos or [] if g not in (cls.NINGUNO, cls.NO_RESPONDE)]


class OtroApoyo(models.TextChoices):
    """Subsidios, incentivos o apoyos que el estudiante ya recibe de otra entidad."""

    NINGUNO = "ninguno", "Ninguno"
    MATRICULA_CERO = "matricula_cero", "Matrícula Cero"
    BECA = "beca", "Beca universitaria"
    OTRO_FONDO = "otro_fondo", "Otro fondo de educación superior"
    CREDITO_CONDONABLE = "credito_condonable", "Crédito condonable"
    OTRO = "otro", "Otro"


class DiaSemana(models.TextChoices):
    LUNES = "lunes", "Lunes"
    MARTES = "martes", "Martes"
    MIERCOLES = "miercoles", "Miércoles"
    JUEVES = "jueves", "Jueves"
    VIERNES = "viernes", "Viernes"
    SABADO = "sabado", "Sábado"
    DOMINGO = "domingo", "Domingo"


class Eps(models.TextChoices):
    """EPS vigentes según el listado de EAPB del Ministerio de Salud (junio de 2025).

    Se guarda el nombre tal cual, así que el valor y la etiqueta son iguales.
    """

    ALIANSALUD_EPS = "Aliansalud EPS", "Aliansalud EPS"
    ANAS_WAYUU_EPSI = "Anas Wayuu EPSI", "Anas Wayuu EPSI"
    ASMET_SALUD = "Asmet Salud", "Asmet Salud"
    ASOCIACION_INDIGENA_DEL_CAUCA_EPSI = (
        "Asociación Indígena del Cauca EPSI (AIC)",
        "Asociación Indígena del Cauca EPSI (AIC)",
    )
    CAJACOPI_ATLANTICO = "Cajacopi Atlántico", "Cajacopi Atlántico"
    CAPITAL_SALUD_EPS_S = "Capital Salud EPS-S", "Capital Salud EPS-S"
    CAPRESOCA = "Capresoca", "Capresoca"
    COMFACHOCO = "Comfachocó", "Comfachocó"
    COMFAORIENTE = "Comfaoriente", "Comfaoriente"
    COMFENALCO_VALLE = "Comfenalco Valle", "Comfenalco Valle"
    COMPENSAR_EPS = "Compensar EPS", "Compensar EPS"
    COOSALUD_EPS = "Coosalud EPS", "Coosalud EPS"
    DUSAKAWI_EPSI = "Dusakawi EPSI", "Dusakawi EPSI"
    EMSSANAR = "Emssanar", "Emssanar"
    EPM = "EPM (Empresas Públicas de Medellín)", "EPM (Empresas Públicas de Medellín)"
    EPS_FAMILIAR_DE_COLOMBIA = "EPS Familiar de Colombia", "EPS Familiar de Colombia"
    EPS_SANITAS = "EPS Sanitas", "EPS Sanitas"
    EPS_SURA = "EPS Sura", "EPS Sura"
    FAMISANAR = "Famisanar", "Famisanar"
    FONDO_DE_PASIVO_SOCIAL_DE_FERROCARRILES_NACIONALES = (
        "Fondo de Pasivo Social de Ferrocarriles Nacionales",
        "Fondo de Pasivo Social de Ferrocarriles Nacionales",
    )
    MALLAMAS_EPSI = "Mallamas EPSI", "Mallamas EPSI"
    MUTUAL_SER = "Mutual Ser", "Mutual Ser"
    NUEVA_EPS = "Nueva EPS", "Nueva EPS"
    PIJAOS_SALUD_EPSI = "Pijaos Salud EPSI", "Pijaos Salud EPSI"
    SALUD_MIA = "Salud Mía", "Salud Mía"
    SALUD_TOTAL_EPS = "Salud Total EPS", "Salud Total EPS"
    SAVIA_SALUD_EPS = "Savia Salud EPS", "Savia Salud EPS"
    SOS = "SOS (Servicio Occidental de Salud)", "SOS (Servicio Occidental de Salud)"
    REGIMEN_ESPECIAL = (
        "Régimen especial o de excepción (Magisterio, Fuerzas Militares, Policía, Ecopetrol, "
        "universidades)",
        "Régimen especial o de excepción (Magisterio, Fuerzas Militares, Policía, Ecopetrol, "
        "universidades)",
    )
    NINGUNA = "No estoy afiliado a ninguna EPS", "No estoy afiliado a ninguna EPS"


class GrupoSisben(enum.Enum):
    """Grupos del SISBÉN IV: cada uno tiene subgrupos numerados del 1 al máximo."""

    A = ("A", 5, "pobreza extrema")
    B = ("B", 7, "pobreza moderada")
    C = ("C", 18, "población vulnerable")
    D = ("D", 21, "población no pobre ni vulnerable")

    def __init__(self, letra: str, maximo: int, descripcion: str):
        self.letra = letra
        self.maximo = maximo
        self.descripcion = descripcion

    @property
    def rango(self) -> str:
        return f"{self.letra}1 a {self.letra}{self.maximo}"

    @classmethod
    def es_valido(cls, letra: str, numero: int) -> bool:
        grupo = cls.__members__.get(letra)
        return grupo is not None and 1 <= numero <= grupo.maximo
