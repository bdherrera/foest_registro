"""Panel del gestor: permisos, visor, aviso de versión nueva y revisión."""

import datetime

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
    RevisionDocumento,
)

D = EstadoDocumento
P = EstadoPostulacion
PDF = b"%PDF-1.4 prueba"


@pytest.fixture
def expediente(beneficiario, persona, convocatoria, requisitos):
    """Postulación presentada y en revisión, con la matrícula cargada."""
    postulacion = servicios.crear_postulacion(persona, convocatoria, ["matricula"])
    documento = postulacion.documentos.get(requisito__tipo_documento__codigo="matricula")
    documento = servicios.cargar_archivo(documento, SimpleUploadedFile("m.pdf", PDF), beneficiario)
    Postulacion.objects.filter(pk=postulacion.pk).update(estado=P.EN_REVISION)
    postulacion.refresh_from_db()
    return postulacion, documento


def _entrar(client, usuario):
    client.force_login(usuario)
    return client


PERMITIDOS = {"revisor", "coordinador"}


@pytest.mark.parametrize(
    "actor", ["dueno", "otro_beneficiario", "revisor", "coordinador", "administrador"]
)
def test_solo_revisor_y_coordinador_entran_al_gestor(client, usuarios, expediente, actor):
    postulacion, documento = expediente
    _entrar(client, usuarios[actor])
    urls = [
        reverse("gestor:bandeja"),
        reverse("gestor:postulacion", args=[postulacion.pk]),
        reverse("gestor:ver_archivo", args=[documento.archivo_id]),
        reverse("gestor:version_documento", args=[documento.pk]),
    ]
    for url in urls:
        codigo = client.get(url).status_code
        assert codigo == (200 if actor in PERMITIDOS else 403), url


@pytest.mark.django_db
def test_sin_sesion_se_pide_ingresar(client):
    respuesta = client.get(reverse("gestor:bandeja"))
    assert respuesta.status_code == 302
    assert respuesta.url.startswith(reverse("gestor:entrar"))


def test_bandeja_lista_lo_pendiente(client, revisor, expediente):
    postulacion, _ = expediente
    respuesta = _entrar(client, revisor).get(reverse("gestor:bandeja"))
    assert str(postulacion.persona) in respuesta.content.decode()


def test_visor_muestra_el_archivo_dentro_del_navegador(client, revisor, expediente):
    _, documento = expediente
    respuesta = _entrar(client, revisor).get(
        reverse("gestor:ver_archivo", args=[documento.archivo_id])
    )
    assert respuesta["Content-Type"] == "application/pdf"
    assert respuesta["Content-Disposition"].startswith("inline")
    assert respuesta["X-Frame-Options"] == "SAMEORIGIN"
    assert respuesta["Cache-Control"] == "private, no-store"
    assert b"".join(respuesta.streaming_content) == PDF
    assert RegistroAuditoria.objects.filter(
        accion="archivo.ver", objeto_id=str(documento.archivo_id), usuario=revisor
    ).exists()


def test_la_pagina_incrusta_el_visor(client, revisor, expediente):
    postulacion, documento = expediente
    url = reverse("gestor:postulacion", args=[postulacion.pk]) + f"?documento={documento.pk}"
    html = _entrar(client, revisor).get(url).content.decode()
    assert "<iframe" in html
    assert reverse("gestor:ver_archivo", args=[documento.archivo_id]) in html
    assert "boton-actualizar" in html


def test_el_aviso_detecta_una_version_nueva(client, revisor, beneficiario, expediente):
    """Flujo de subsanación: el gestor observa, el estudiante sube otra versión."""
    postulacion, documento = expediente
    _entrar(client, revisor)
    url_version = reverse("gestor:version_documento", args=[documento.pk])
    antes = client.get(url_version).json()["archivo"]

    servicios.revisar_documento(documento, D.SUBSANABLE, revisor, "Recibo ilegible")
    Postulacion.objects.filter(pk=postulacion.pk).update(estado=P.SUBSANACION)
    documento.refresh_from_db()
    servicios.cargar_archivo(documento, SimpleUploadedFile("m2.pdf", PDF), beneficiario)

    despues = client.get(url_version).json()
    assert despues["archivo"] != antes
    assert despues["estado"] == D.EN_REVISION


def test_revisar_guarda_historial(client, revisor, expediente):
    postulacion, documento = expediente
    respuesta = _entrar(client, revisor).post(
        reverse("gestor:revisar", args=[documento.pk]),
        {"estado": D.CUMPLE, "comentario": "", "archivo_visto": str(documento.archivo_id)},
    )
    assert respuesta.status_code == 302
    documento.refresh_from_db()
    assert documento.estado == D.CUMPLE
    revision = RevisionDocumento.objects.get(documento=documento)
    assert revision.archivo_id == documento.archivo_id
    assert revision.revisor == revisor


def test_no_se_revisa_una_version_que_el_gestor_no_vio(client, revisor, beneficiario, expediente):
    postulacion, documento = expediente
    visto = str(documento.archivo_id)
    DocumentoRequerido.objects.filter(pk=documento.pk).update(estado=D.PENDIENTE)
    Postulacion.objects.filter(pk=postulacion.pk).update(estado=P.BORRADOR)
    documento.refresh_from_db()
    servicios.cargar_archivo(documento, SimpleUploadedFile("otra.pdf", PDF), beneficiario)
    Postulacion.objects.filter(pk=postulacion.pk).update(estado=P.EN_REVISION)

    _entrar(client, revisor).post(
        reverse("gestor:revisar", args=[documento.pk]),
        {"estado": D.CUMPLE, "archivo_visto": visto},
    )
    documento.refresh_from_db()
    assert documento.estado == D.EN_REVISION
    assert not RevisionDocumento.objects.exists()


def test_subsanable_exige_comentario_y_pone_fecha_limite(revisor, expediente):
    _, documento = expediente
    with pytest.raises(servicios.ReglaIncumplida):
        servicios.revisar_documento(documento, D.SUBSANABLE, revisor, "")
    documento = servicios.revisar_documento(documento, D.SUBSANABLE, revisor, "Falta firma")
    assert documento.observacion == "Falta firma"
    assert documento.fecha_limite_correccion is not None


@pytest.mark.parametrize(
    ("inicio", "dias", "fin"),
    [
        (datetime.date(2026, 12, 4), 1, datetime.date(2026, 12, 7)),  # viernes → lunes
        (datetime.date(2026, 12, 7), 5, datetime.date(2026, 12, 14)),
    ],
)
def test_dias_habiles(inicio, dias, fin):
    assert servicios.sumar_dias_habiles(inicio, dias) == fin


def test_el_gestor_ve_el_radicado_pero_no_lo_registra(client, coordinador, expediente):
    postulacion, _ = expediente
    Postulacion.objects.filter(pk=postulacion.pk).update(
        numero_radicado="2026-ER-0099", fecha_radicado=datetime.date(2026, 2, 10)
    )
    pagina = _entrar(client, coordinador).get(reverse("gestor:postulacion", args=[postulacion.pk]))
    assert "2026-ER-0099" in pagina.content.decode()
    assert "Guardar radicado" not in pagina.content.decode()


def test_el_personal_no_registra_radicado(coordinador, expediente):
    postulacion, _ = expediente
    from apps.nucleo.estados import TransicionNoPermitida

    with pytest.raises(TransicionNoPermitida):
        servicios.registrar_radicado(postulacion, "1", datetime.date(2026, 1, 1), coordinador)


def test_cambiar_estado_desde_el_panel(client, revisor, expediente):
    postulacion, _ = expediente
    _entrar(client, revisor).post(
        reverse("gestor:cambiar_estado", args=[postulacion.pk]), {"destino": P.CASO_JUNTA}
    )
    postulacion.refresh_from_db()
    assert postulacion.estado == P.CASO_JUNTA


def test_ingreso_del_gestor_lleva_a_la_bandeja(client, revisor):
    revisor.set_password("clave-larga-segura-123")
    revisor.save()
    respuesta = client.post(
        reverse("gestor:entrar"),
        {"username": "revisor@ejemplo.com", "password": "clave-larga-segura-123"},
    )
    assert respuesta.url == reverse("gestor:bandeja")


def test_encabezado_lleva_a_la_bandeja_al_revisor(client, revisor):
    client.force_login(revisor)
    respuesta = client.get(reverse("gestor:bandeja"))
    assert f'href="{reverse("gestor:bandeja")}">Postulaciones</a>' in respuesta.content.decode()


def test_encabezado_lleva_al_portal_al_beneficiario(client, persona, beneficiario):
    client.force_login(beneficiario)
    respuesta = client.get(reverse("portal:inicio"))
    assert f'href="{reverse("portal:inicio")}">Postulaciones</a>' in respuesta.content.decode()
