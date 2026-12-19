"""Datos ficticios comunes a las pruebas. Nunca usar datos reales."""

import datetime

import pytest
from django.contrib.auth.models import Group
from django.utils import timezone

from apps.catalogos.models import Institucion, Programa
from apps.convocatorias.models import (
    Convocatoria,
    EstadoConvocatoria,
    Regimen,
    Requisito,
    TipoDocumento,
    Tramite,
)
from apps.nucleo import roles
from apps.nucleo.models import Contacto, Persona, Usuario
from apps.postulaciones.models import (
    BeneficioSolicitado,
    DatosAcademicos,
    FormularioSolicitud,
    Postulacion,
)
from apps.postulaciones.textos import DECLARACIONES


def programa_ficticio() -> Programa:
    """Programa ficticio del catálogo SNIES."""
    institucion, _ = Institucion.objects.get_or_create(nombre_oficial="UNIVERSIDAD FICTICIA")
    programa, _ = Programa.objects.get_or_create(
        snies="900001",
        defaults={
            "institucion": institucion,
            "nombre": "DERECHO",
            "nivel": "profesional",
            "modalidad": "Presencial",
            "municipio": "Bogotá",
        },
    )
    return programa


def completar_formulario(postulacion, modalidad: str = "ea") -> None:
    """Deja el formulario GE-F041 completo con datos ficticios (para poder enviar)."""
    DatosAcademicos.objects.update_or_create(
        postulacion=postulacion,
        defaults={
            "programa": programa_ficticio(),
            "institucion_texto": "UNIVERSIDAD FICTICIA",
            "programa_texto": "DERECHO",
            "snies": "900001",
            "semestre": 2,
            "ciudad": "Bogotá",
            "nivel": "pregrado",
            "modalidad": "presencial",
            "horario": "diurno",
            "promedio": "4.20",
            "materias_inscritas": 6,
            "materias_aprobadas": 6,
            "materias_perdidas": 0,
            "continua_mismo_programa": True,
        },
    )
    FormularioSolicitud.objects.update_or_create(
        postulacion=postulacion,
        defaults={
            "lugar_expedicion": "Tocancipá",
            "estado_civil": "soltero",
            "eps": "Salud Total EPS",
            "otros_apoyos": ["ninguno"],
            "grupos_poblacionales": ["ninguno"],
            "afiliacion_eps": "beneficiario",
            "trabaja": False,
            "vivienda": "familiar",
            "estrato": 2,
            "personas_hogar": 4,
            "emergencia_nombre": "Familiar Ficticio",
            "emergencia_telefono": "3000000009",
            "emergencia_parentesco": "Madre",
            "colegio": "Colegio Ficticio",
            "icfes_puntaje": 300,
            "icfes_anio": 2021,
            "valor_matricula": 2500000,
            "declaraciones": [True] * len(DECLARACIONES),
        },
    )
    if modalidad:
        BeneficioSolicitado.objects.update_or_create(
            postulacion=postulacion, tipo="incentivo", defaults={"modalidad": modalidad}
        )


def crear_usuario(correo: str, rol: str | None = None) -> Usuario:
    usuario = Usuario.objects.create_user(correo)
    if rol:
        usuario.groups.add(Group.objects.get(name=rol))
    return usuario


@pytest.fixture
def beneficiario(db):
    return crear_usuario("ana@ejemplo.com", roles.BENEFICIARIO)


@pytest.fixture
def otro_beneficiario(db):
    return crear_usuario("otro@ejemplo.com", roles.BENEFICIARIO)


@pytest.fixture
def revisor(db):
    return crear_usuario("revisor@ejemplo.com", roles.REVISOR)


@pytest.fixture
def coordinador(db):
    return crear_usuario("coordinador@ejemplo.com", roles.COORDINADOR)


@pytest.fixture
def administrador(db):
    return crear_usuario("admin@ejemplo.com", roles.ADMINISTRADOR)


@pytest.fixture
def usuarios(beneficiario, otro_beneficiario, revisor, coordinador, administrador):
    return {
        "dueno": beneficiario,
        "otro_beneficiario": otro_beneficiario,
        "revisor": revisor,
        "coordinador": coordinador,
        "administrador": administrador,
    }


@pytest.fixture
def persona(beneficiario):
    persona = Persona.objects.create(
        tipo_documento="CC",
        numero_documento="1000000001",
        nombres="Ana",
        apellidos="Prueba",
        fecha_nacimiento=datetime.date(2004, 3, 15),
        fecha_expedicion=datetime.date(2022, 3, 20),
        usuario=beneficiario,
    )
    Contacto.objects.create(
        persona=persona,
        correo_1=beneficiario.email,
        celular_1="3000000001",
        direccion="Calle ficticia 1",
    )
    return persona


@pytest.fixture
def regimen_2016(db):
    return Regimen.objects.create(
        codigo="012/2016", nombre="Acuerdo 012 de 2016", vigente_desde="2016-1"
    )


@pytest.fixture
def regimen_2023(db):
    return Regimen.objects.create(
        codigo="02/2023", nombre="Acuerdo 02 de 2023", vigente_desde="2024-1"
    )


@pytest.fixture
def regimen_2025(db):
    return Regimen.objects.create(
        codigo="023/2025", nombre="Acuerdo 023 de 2025", vigente_desde="2026-1"
    )


@pytest.fixture
def convocatoria(db):
    hoy = timezone.localdate()
    return Convocatoria.objects.create(
        periodo="2026-1",
        fecha_apertura=hoy - datetime.timedelta(days=10),
        fecha_cierre=hoy + datetime.timedelta(days=10),
        estado=EstadoConvocatoria.ABIERTA,
    )


@pytest.fixture
def tipos(db):
    datos = {
        "diploma": {"nombre": "Diploma de bachiller", "permanente": True},
        "icfes": {"nombre": "Resultado ICFES", "permanente": True},
        "cedula": {"nombre": "Documento de identidad", "es_identidad": True},
        "sisben": {"nombre": "Certificado SISBÉN", "vigencia_meses": 12},
        "matricula": {"nombre": "Recibo de matrícula"},
        "pagare": {"nombre": "Pagaré"},
        "cuenta": {"nombre": "Certificado bancario"},
    }
    return {
        codigo: TipoDocumento.objects.create(codigo=codigo, **campos)
        for codigo, campos in datos.items()
    }


@pytest.fixture
def requisitos(regimen_2025, regimen_2023, tipos):
    """Matriz pequeña: mismos documentos para los tres trámites en ambos regímenes."""
    filas = []
    for regimen in (regimen_2025, regimen_2023):
        for tramite in Tramite.values:
            for codigo in ("diploma", "icfes", "cedula", "sisben", "matricula", "pagare"):
                filas.append(
                    Requisito(regimen=regimen, tramite=tramite, tipo_documento=tipos[codigo])
                )
            filas.append(
                Requisito(
                    regimen=regimen,
                    tramite=tramite,
                    beneficio="transporte",
                    tipo_documento=tipos["cuenta"],
                )
            )
    return Requisito.objects.bulk_create(filas)


@pytest.fixture
def postulacion(persona, convocatoria, regimen_2025):
    postulacion = Postulacion.objects.create(
        persona=persona,
        convocatoria=convocatoria,
        tramite=Tramite.PRIMERA_VEZ,
        regimen=regimen_2025,
    )
    completar_formulario(postulacion)
    return postulacion
