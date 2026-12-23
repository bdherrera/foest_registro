"""Consulta de documentos que cumplieron: permisos, qué se lista, filtros y visor."""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.nucleo.models import RegistroAuditoria
from apps.postulaciones import servicios
from apps.postulaciones.models import (
    DocumentoRequerido,
    EstadoDocumento,
    EstadoPostulacion,
    Postulacion,
)

D = EstadoDocumento
P = EstadoPostulacion
URL = "/gestor/documentos/"
PDF = b"%PDF-1.4 prueba"


@pytest.fixture
def documentos(beneficiario, revisor, persona, convocatoria, requisitos):
    """Postulación en revisión: matrícula marcada Cumple y pagaré todavía en revisión."""
    postulacion = servicios.crear_postulacion(persona, convocatoria, ["matricula"])
    cargados = {}
    for codigo in ("matricula", "pagare"):
        documento = postulacion.documentos.get(requisito__tipo_documento__codigo=codigo)
        archivo = SimpleUploadedFile(f"{codigo}.pdf", PDF)
        cargados[codigo] = servicios.cargar_archivo(documento, archivo, beneficiario)
    Postulacion.objects.filter(pk=postulacion.pk).update(estado=P.EN_REVISION)
    matricula = DocumentoRequerido.objects.get(pk=cargados["matricula"].pk)
    cargados["matricula"] = servicios.revisar_documento(
        matricula, D.CUMPLE, revisor, "", archivo_visto=str(matricula.archivo_id)
    )
    return cargados


def _listados(respuesta) -> set:
    return {d.pk for p in respuesta.context["pagina"] for d in p.cumplidos}


@pytest.mark.parametrize(
    ("actor", "codigo"),
    [
        ("dueno", 403),
        ("otro_beneficiario", 403),
        ("revisor", 200),
        ("coordinador", 200),
        ("administrador", 403),
    ],
)
def test_solo_revisor_y_coordinador_consultan(client, usuarios, documentos, actor, codigo):
    client.force_login(usuarios[actor])
    assert client.get(URL, {"ver": documentos["matricula"].pk}).status_code == codigo


@pytest.mark.django_db
def test_sin_sesion_se_pide_ingresar(client):
    assert client.get(URL).url.startswith(reverse("gestor:entrar"))


def test_solo_lista_los_que_cumplieron(client, revisor, documentos):
    client.force_login(revisor)
    assert _listados(client.get(URL)) == {documentos["matricula"].pk}


@pytest.mark.parametrize("estado", [P.CUMPLE, P.NO_CUMPLE, P.SUBSANACION])
def test_sigue_disponible_despues_de_la_revision(client, coordinador, documentos, estado):
    Postulacion.objects.update(estado=estado)
    client.force_login(coordinador)
    assert documentos["matricula"].pk in _listados(client.get(URL))


def test_los_reutilizados_cuentan_cuando_la_postulacion_cumple(client, revisor, documentos):
    pagare = documentos["pagare"]
    DocumentoRequerido.objects.filter(pk=pagare.pk).update(estado=D.REUTILIZADO)
    client.force_login(revisor)
    assert pagare.pk not in _listados(client.get(URL))
    Postulacion.objects.update(estado=P.CUMPLE)
    assert pagare.pk in _listados(client.get(URL))


@pytest.mark.parametrize(
    ("filtros", "aparece"),
    [
        ({"q": "1000000001"}, True),
        ({"q": "ana prueba"}, True),
        ({"q": "ana otra"}, False),
        ({"tipo": "matricula"}, True),
        ({"tipo": "pagare"}, False),
        ({"periodo": "2026-1"}, True),
        ({"periodo": "2020-1"}, False),
        ({"postulacion": "cumple"}, False),
        ({"pagina": "no-es-numero"}, True),
    ],
)
def test_filtros(client, revisor, documentos, filtros, aparece):
    client.force_login(revisor)
    assert bool(_listados(client.get(URL, filtros))) is aparece


def test_ver_muestra_el_archivo_y_quien_lo_aprobo(client, revisor, documentos):
    matricula = documentos["matricula"]
    client.force_login(revisor)
    respuesta = client.get(URL, {"ver": matricula.pk})
    pagina = respuesta.content.decode()
    assert f'<iframe src="{reverse("gestor:ver_archivo", args=[matricula.archivo_id])}"' in pagina
    assert respuesta.context["aprobacion"].revisor == revisor


@pytest.mark.parametrize("valor", ["pagare", "no-es-uuid"])
def test_no_abre_uno_que_no_ha_cumplido(client, revisor, documentos, valor):
    ver = documentos[valor].pk if valor in documentos else valor
    client.force_login(revisor)
    respuesta = client.get(URL, {"ver": ver})
    assert respuesta.status_code == 200
    assert respuesta.context["elegido"] is None


def test_listar_no_abre_archivos_ni_los_registra_como_vistos(client, revisor, documentos):
    client.force_login(revisor)
    assert "<iframe" not in client.get(URL).content.decode()
    assert not RegistroAuditoria.objects.filter(accion="archivo.ver").exists()


def test_la_bandeja_enlaza_la_consulta(client, revisor, documentos):
    client.force_login(revisor)
    assert f'href="{URL}"' in client.get(reverse("gestor:bandeja")).content.decode()
