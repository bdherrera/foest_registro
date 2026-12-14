"""Exportación a Excel desde el panel del gestor."""

from io import BytesIO

import pytest
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from apps.nucleo.models import RegistroAuditoria
from apps.postulaciones import servicios
from apps.postulaciones.models import EstadoPostulacion, Postulacion
from apps.reportes.exportar import COLUMNAS
from tests.conftest import completar_formulario

P = EstadoPostulacion
pytestmark = pytest.mark.django_db


@pytest.fixture
def presentada(persona, convocatoria, requisitos):
    postulacion = servicios.crear_postulacion(persona, convocatoria, ["incentivo", "transporte"])
    completar_formulario(postulacion)
    Postulacion.objects.filter(pk=postulacion.pk).update(
        estado=P.EN_REVISION, fecha_presentacion=timezone.now(), numero_radicado="R-001"
    )
    return postulacion


def _libro(respuesta):
    return load_workbook(BytesIO(respuesta.content))


def _fila(ws, fila: int) -> dict:
    encabezados = [c.value for c in ws[3]]
    return dict(zip(encabezados, [c.value for c in ws[fila]], strict=True))


def test_exporta_con_el_formato_de_la_base_oficial(client, revisor, presentada):
    client.force_login(revisor)
    respuesta = client.get(reverse("gestor:exportar"), {"periodo": "2026-1"})
    assert respuesta.status_code == 200
    assert respuesta["Content-Type"].startswith("application/vnd.openxmlformats")
    libro = _libro(respuesta)
    assert libro.sheetnames == ["BASE DE DATOS", "FORMULARIO VIRTUAL", "DOCUMENTOS"]
    ws = libro["BASE DE DATOS"]
    assert ws["A1"].value.startswith("FONDO PARA LA EDUCACIÓN SUPERIOR")
    assert [c.value for c in ws[3]] == [encabezado for _, encabezado, _ in COLUMNAS]
    fila = _fila(ws, 4)
    assert fila["NÚMERO DE DOCUMENTO"] == presentada.persona.numero_documento
    assert fila["No. RADICADO EN EL STICKER"] == "R-001"
    assert fila["TIPO DE POSTULACIÓN"] == "PRIMERA VEZ"
    assert fila["INCENTIVO"] == "INCENTIVO A LA EXCELENCIA ACADÉMICA"
    assert fila["SUBSIDIO Y/O APOYOS"] == "SUBSIDIO DE TRANSPORTE"
    assert fila["UNIVERSIDAD"] == "UNIVERSIDAD FICTICIA"
    assert fila["PROGRAMA"] == "DERECHO"
    assert fila["ESTADO MATERIAS"] == "TODAS APROBADAS"
    assert fila["FORMULARIO FOEST VIRTUAL"] == "CUMPLE"
    assert fila["PAGARÉ"] == "PENDIENTE"
    assert fila["RESULTADO INCENTIVO"] == "PENDIENTE"
    assert ws.max_row == 4
    documentos = libro["DOCUMENTOS"]
    assert documentos.max_row - 1 == presentada.documentos.count()


def test_no_exporta_borradores_ni_historicos(client, revisor, presentada, otro_beneficiario):
    Postulacion.objects.filter(pk=presentada.pk).update(estado=P.BORRADOR)
    client.force_login(revisor)
    ws = _libro(client.get(reverse("gestor:exportar")))["BASE DE DATOS"]
    assert ws.max_row == 3


def test_respeta_el_filtro_de_estado(client, coordinador, presentada):
    client.force_login(coordinador)
    vacio = _libro(client.get(reverse("gestor:exportar"), {"estado": "cumple"}))
    assert vacio["BASE DE DATOS"].max_row == 3
    lleno = _libro(client.get(reverse("gestor:exportar"), {"estado": "en_revision"}))
    assert lleno["BASE DE DATOS"].max_row == 4


def test_la_exportacion_queda_en_auditoria(client, revisor, presentada):
    client.force_login(revisor)
    client.get(reverse("gestor:exportar"))
    registro = RegistroAuditoria.objects.get(accion="postulaciones.exportar")
    assert registro.usuario == revisor
    assert registro.despues["filas"] == 1


def test_solo_el_personal_exporta(client, beneficiario, presentada):
    client.force_login(beneficiario)
    assert client.get(reverse("gestor:exportar")).status_code == 403
