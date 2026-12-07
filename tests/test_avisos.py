"""Correos de aviso y cierre automático de subsanaciones vencidas."""

import datetime
from unittest import mock

import pytest
from django.core import mail
from django.core.management import call_command

from apps.nucleo.estados import TransicionNoPermitida
from apps.nucleo.models import RegistroAuditoria
from apps.postulaciones import avisos
from apps.postulaciones.estados import maquina_postulacion
from apps.postulaciones.models import (
    Archivo,
    DocumentoRequerido,
    EstadoDocumento,
    EstadoPostulacion,
    Postulacion,
)
from apps.postulaciones.subsanacion import procesar

P = EstadoPostulacion
D = EstadoDocumento
pytestmark = pytest.mark.django_db


@pytest.fixture
def checklist(postulacion, requisitos, tipos):
    archivo = Archivo.objects.create(
        persona=postulacion.persona,
        tipo_documento=tipos["matricula"],
        archivo="personas/x/matricula/a.pdf",
        nombre_original="a.pdf",
        tipo_mime="application/pdf",
        tamano=10,
        sha256="0" * 64,
    )
    for requisito in requisitos[:6]:
        DocumentoRequerido.objects.create(
            postulacion=postulacion, requisito=requisito, archivo=archivo, estado=D.EN_REVISION
        )
    return postulacion.documentos.all()


def _estado(postulacion, estado):
    Postulacion.objects.filter(pk=postulacion.pk).update(estado=estado)
    postulacion.refresh_from_db()


def test_al_enviar_llega_el_correo_con_el_siguiente_paso(
    beneficiario, postulacion, checklist, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        maquina_postulacion.transicionar(postulacion, P.PRESENTADA, beneficiario)
    assert len(mail.outbox) == 1
    correo = mail.outbox[0]
    assert correo.to == [beneficiario.email]
    assert "Recibimos su postulación FOEST 2026-1" in correo.subject
    assert "radique la carpeta física" in correo.body
    assert postulacion.codigo_formulario in correo.body
    assert f"/portal/postulaciones/{postulacion.pk}/" in correo.body
    assert correo.alternatives and "Ver mi postulación" in correo.alternatives[0][0]
    assert RegistroAuditoria.objects.filter(accion="aviso.enviado").count() == 1


def test_subsanacion_lista_lo_que_debe_corregir_y_el_plazo(
    revisor, postulacion, checklist, django_capture_on_commit_callbacks
):
    _estado(postulacion, P.EN_REVISION)
    documento = checklist.first()
    DocumentoRequerido.objects.filter(pk=documento.pk).update(
        estado=D.SUBSANABLE,
        observacion="El recibo está borroso",
        fecha_limite_correccion=datetime.date(2026, 2, 13),
    )
    with django_capture_on_commit_callbacks(execute=True):
        maquina_postulacion.transicionar(postulacion, P.SUBSANACION, revisor)
    cuerpo = mail.outbox[0].body
    assert "El recibo está borroso" in cuerpo
    assert "13/02/2026" in cuerpo


def test_no_hay_correo_al_pasar_a_revision_desde_presentada(
    revisor, postulacion, checklist, django_capture_on_commit_callbacks
):
    _estado(postulacion, P.PRESENTADA)
    with django_capture_on_commit_callbacks(execute=True):
        maquina_postulacion.transicionar(postulacion, P.EN_REVISION, revisor)
    assert mail.outbox == []


def test_si_la_transicion_falla_no_sale_correo(
    revisor, postulacion, checklist, django_capture_on_commit_callbacks
):
    _estado(postulacion, P.EN_REVISION)
    with django_capture_on_commit_callbacks(execute=True), pytest.raises(TransicionNoPermitida):
        maquina_postulacion.transicionar(postulacion, P.CUMPLE, revisor)  # sin radicado
    assert mail.outbox == []


def test_si_falla_el_correo_el_estado_igual_cambia(
    beneficiario, postulacion, checklist, django_capture_on_commit_callbacks
):
    with (
        mock.patch("apps.postulaciones.tasks.enviar_aviso.delay", side_effect=OSError),
        mock.patch("apps.postulaciones.avisos.enviar", side_effect=OSError),
        django_capture_on_commit_callbacks(execute=True),
    ):
        maquina_postulacion.transicionar(postulacion, P.PRESENTADA, beneficiario)
    postulacion.refresh_from_db()
    assert postulacion.estado == P.PRESENTADA


def test_sin_usuario_usa_el_correo_de_contacto(postulacion, persona):
    persona.usuario = None
    persona.save()
    assert avisos.destinatario(postulacion) == "ana@ejemplo.com"


@pytest.mark.parametrize(
    ("origen", "destino", "evento"),
    [
        (P.SUBSANACION, P.EN_REVISION, "correcciones_recibidas"),
        (P.EN_REVISION, P.CUMPLE, "cumple"),
        (P.EN_REVISION, P.NO_CUMPLE, "no_cumple"),
        (P.PRESENTADA, P.EN_REVISION, None),
    ],
)
def test_eventos(origen, destino, evento):
    assert avisos.evento_de(origen, destino) == evento


@pytest.mark.parametrize("evento", list(avisos.ASUNTOS))
def test_todas_las_plantillas_se_arman(postulacion, evento):
    assert avisos.enviar(postulacion.pk, evento)
    assert "Hola, Ana" in mail.outbox[-1].body


# --- Plazos de subsanación -------------------------------------------------------------------


def _en_subsanacion(postulacion, checklist, limite):
    _estado(postulacion, P.SUBSANACION)
    DocumentoRequerido.objects.filter(pk=checklist.first().pk).update(
        estado=D.SUBSANABLE, observacion="Falta firma", fecha_limite_correccion=limite
    )


def test_vencido_el_plazo_queda_no_cumple(postulacion, checklist):
    _en_subsanacion(postulacion, checklist, datetime.date(2026, 3, 2))
    assert procesar(hoy=datetime.date(2026, 3, 3)) == {"cerradas": 1, "recordatorios": 0}
    postulacion.refresh_from_db()
    assert postulacion.estado == P.NO_CUMPLE


def test_el_ultimo_dia_aun_puede_corregir(postulacion, checklist):
    _en_subsanacion(postulacion, checklist, datetime.date(2026, 3, 2))
    procesar(hoy=datetime.date(2026, 3, 2))
    postulacion.refresh_from_db()
    assert postulacion.estado == P.SUBSANACION


def test_recordatorio_dos_dias_habiles_antes(postulacion, checklist):
    # Viernes 27 de febrero + 2 días hábiles = martes 3 de marzo.
    _en_subsanacion(postulacion, checklist, datetime.date(2026, 3, 3))
    assert procesar(hoy=datetime.date(2026, 2, 27)) == {"cerradas": 0, "recordatorios": 1}
    assert "vence pronto" in mail.outbox[0].subject


def test_comando_procesar_subsanaciones(postulacion, checklist, capsys):
    _en_subsanacion(postulacion, checklist, datetime.date(2020, 1, 1))
    call_command("procesar_subsanaciones")
    assert "Cerradas: 1" in capsys.readouterr().out
