"""Formulario en PDF para firmar."""

import io

import pytest
from django.urls import reverse
from pypdf import PdfReader

from apps.nucleo.models import RegistroAuditoria
from apps.postulaciones.formulario_pdf import generar
from apps.postulaciones.models import DatosAcademicos

pytestmark = pytest.mark.django_db


def _texto(pdf: bytes) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)


@pytest.fixture
def checklist_simple(postulacion, requisitos):
    from apps.postulaciones.models import DocumentoRequerido

    DocumentoRequerido.objects.create(postulacion=postulacion, requisito=requisitos[0])


def test_el_formulario_trae_los_datos_y_el_codigo(postulacion, checklist_simple):
    texto = _texto(generar(postulacion))
    assert "FORMULARIO DE POSTULACIÓN FOEST" in texto
    assert postulacion.codigo_formulario in texto
    assert "Ana Prueba" in texto
    assert "1000000001" in texto
    assert "Universidad Ficticia" in texto
    assert "Diploma de bachiller" in texto
    assert "Ley 1581" in texto
    assert "Firma del estudiante" in texto


def test_el_estudiante_lo_descarga(client, beneficiario, postulacion):
    client.force_login(beneficiario)
    respuesta = client.get(reverse("portal:formulario", args=[postulacion.pk]))
    assert respuesta.status_code == 200
    assert respuesta["Content-Type"] == "application/pdf"
    assert respuesta["Content-Disposition"].startswith("attachment")
    assert respuesta.content.startswith(b"%PDF-")
    assert RegistroAuditoria.objects.filter(accion="formulario.descargar").exists()


def test_sin_datos_academicos_no_se_genera(client, beneficiario, postulacion):
    DatosAcademicos.objects.filter(postulacion=postulacion).delete()
    client.force_login(beneficiario)
    respuesta = client.get(reverse("portal:formulario", args=[postulacion.pk]))
    assert respuesta.status_code == 302


def test_otra_persona_no_lo_descarga(client, otro_beneficiario, postulacion):
    from apps.nucleo.models import Persona

    Persona.objects.create(
        tipo_documento="CC",
        numero_documento="1000000009",
        nombres="Otra",
        apellidos="P",
        usuario=otro_beneficiario,
    )
    client.force_login(otro_beneficiario)
    assert client.get(reverse("portal:formulario", args=[postulacion.pk])).status_code == 404


def test_el_gestor_ve_el_codigo(client, revisor, postulacion):
    client.force_login(revisor)
    pagina = client.get(reverse("gestor:postulacion", args=[postulacion.pk])).content.decode()
    assert postulacion.codigo_formulario in pagina
