"""El gestor corrige el trámite o régimen propuesto y la checklist se recalcula."""

import pytest
from django.urls import reverse

from apps.convocatorias.models import Requisito, TipoDocumento, Tramite
from apps.nucleo.estados import TransicionNoPermitida
from apps.nucleo.models import RegistroAuditoria
from apps.postulaciones import servicios
from apps.postulaciones.models import EstadoDocumento, EstadoPostulacion, Postulacion

pytestmark = pytest.mark.django_db


@pytest.fixture
def notas(regimen_2025, requisitos):
    """Documento que solo pide la renovación."""
    tipo = TipoDocumento.objects.create(codigo="notas", nombre="Notas del último periodo")
    Requisito.objects.create(regimen=regimen_2025, tramite=Tramite.RENOVACION, tipo_documento=tipo)
    return tipo


@pytest.fixture
def nueva(persona, convocatoria, regimen_2023, regimen_2025, requisitos, notas):
    return servicios.crear_postulacion(persona, convocatoria, ["matricula"])


def _codigos(postulacion):
    return set(postulacion.documentos.values_list("requisito__tipo_documento__codigo", flat=True))


def test_en_borrador_recalcula_la_checklist(nueva, revisor, regimen_2025):
    assert nueva.tramite == Tramite.PRIMERA_VEZ
    assert "notas" not in _codigos(nueva)
    servicios.corregir_tramite(
        nueva, Tramite.RENOVACION, regimen_2025, "Tuvo beneficio en 2025-2", revisor
    )
    nueva.refresh_from_db()
    assert nueva.tramite == Tramite.RENOVACION
    documento = nueva.documentos.get(requisito__tipo_documento__codigo="notas")
    assert documento.estado == EstadoDocumento.PENDIENTE
    registro = RegistroAuditoria.objects.get(accion="postulacion.corregir_tramite")
    assert registro.antes["tramite"] == Tramite.PRIMERA_VEZ
    assert registro.despues["motivo"] == "Tuvo beneficio en 2025-2"


def test_ya_enviada_pide_lo_nuevo_como_subsanable(nueva, revisor, regimen_2025):
    Postulacion.objects.filter(pk=nueva.pk).update(estado=EstadoPostulacion.EN_REVISION)
    servicios.corregir_tramite(nueva, Tramite.RENOVACION, regimen_2025, "Base histórica", revisor)
    documento = nueva.documentos.get(requisito__tipo_documento__codigo="notas")
    assert documento.estado == EstadoDocumento.SUBSANABLE
    assert "Renovación" in documento.observacion
    assert documento.fecha_limite_correccion is not None


def test_cambio_de_regimen_quita_lo_que_ya_no_aplica(nueva, revisor, regimen_2025):
    servicios.corregir_tramite(nueva, Tramite.RENOVACION, regimen_2025, "Renovación", revisor)
    servicios.corregir_tramite(nueva, Tramite.PRIMERA_VEZ, regimen_2025, "Me equivoqué", revisor)
    assert "notas" not in _codigos(nueva)


def test_exige_motivo(nueva, revisor, regimen_2025):
    with pytest.raises(servicios.ReglaIncumplida):
        servicios.corregir_tramite(nueva, Tramite.RENOVACION, regimen_2025, "  ", revisor)


def test_el_beneficiario_no_puede(nueva, beneficiario, regimen_2025):
    with pytest.raises(TransicionNoPermitida):
        servicios.corregir_tramite(nueva, Tramite.RENOVACION, regimen_2025, "Yo", beneficiario)


def test_no_se_corrige_con_decision_final(nueva, revisor, regimen_2025):
    Postulacion.objects.filter(pk=nueva.pk).update(estado=EstadoPostulacion.CUMPLE)
    with pytest.raises(servicios.ReglaIncumplida):
        servicios.corregir_tramite(nueva, Tramite.RENOVACION, regimen_2025, "Tarde", revisor)


def test_desde_el_gestor(client, nueva, revisor, regimen_2025):
    client.force_login(revisor)
    pagina = client.get(reverse("gestor:postulacion", args=[nueva.pk])).content.decode()
    assert "Corregir trámite o régimen" in pagina
    client.post(
        reverse("gestor:corregir_tramite", args=[nueva.pk]),
        {"tramite": Tramite.REINTEGRO, "regimen": regimen_2025.pk, "motivo": "Recesos en 2025"},
    )
    nueva.refresh_from_db()
    assert nueva.tramite == Tramite.REINTEGRO
