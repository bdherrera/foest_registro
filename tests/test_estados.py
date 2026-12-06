"""Motor de estados: cada transición se intenta con cada rol."""

import datetime

import pytest

from apps.nucleo.estados import TransicionNoPermitida
from apps.nucleo.models import RegistroAuditoria
from apps.postulaciones.estados import maquina_documento, maquina_postulacion
from apps.postulaciones.models import (
    Archivo,
    DocumentoRequerido,
    EstadoDocumento,
    EstadoPostulacion,
    Postulacion,
)

P = EstadoPostulacion
D = EstadoDocumento
ACTORES = ("dueno", "otro_beneficiario", "revisor", "coordinador", "administrador")


def _poner_estado(obj, estado):
    type(obj).objects.filter(pk=obj.pk).update(estado=estado)
    obj.refresh_from_db()


@pytest.fixture
def checklist(postulacion, requisitos, tipos):
    """Checklist con todos los obligatorios cargados y aprobados."""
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
            postulacion=postulacion, requisito=requisito, archivo=archivo, estado=D.CUMPLE
        )
    return postulacion.documentos.all()


def _radicar(postulacion):
    Postulacion.objects.filter(pk=postulacion.pk).update(
        numero_radicado="2026-000123", fecha_radicado=datetime.date(2026, 1, 20)
    )


# (origen, destino, actores que sí pueden)
CASOS_POSTULACION = [
    (P.BORRADOR, P.PRESENTADA, {"dueno"}),
    (P.PRESENTADA, P.EN_REVISION, {"revisor", "coordinador"}),
    (P.EN_REVISION, P.CASO_JUNTA, {"revisor", "coordinador"}),
    (P.EN_REVISION, P.CUMPLE, {"revisor", "coordinador"}),
    (P.EN_REVISION, P.NO_CUMPLE, {"revisor", "coordinador"}),
    (P.CASO_JUNTA, P.CUMPLE, {"coordinador"}),
    (P.CASO_DNP, P.NO_CUMPLE, {"coordinador"}),
    (P.SUBSANACION, P.EN_REVISION, {"dueno"}),
    (P.SUBSANACION, P.NO_CUMPLE, {"coordinador"}),
    (P.PRESENTADA, P.RENUNCIA, {"dueno", "coordinador"}),
    (P.BORRADOR, P.EXTEMPORANEA, {"coordinador"}),
]


@pytest.mark.parametrize(("origen", "destino", "permitidos"), CASOS_POSTULACION)
@pytest.mark.parametrize("actor", ACTORES)
def test_transiciones_de_postulacion_por_rol(
    usuarios, postulacion, checklist, origen, destino, permitidos, actor
):
    _radicar(postulacion)
    _poner_estado(postulacion, origen)
    if actor in permitidos:
        resultado = maquina_postulacion.transicionar(postulacion, destino, usuarios[actor])
        assert resultado.estado == destino
        assert RegistroAuditoria.objects.filter(objeto_id=str(postulacion.pk)).exists()
    else:
        with pytest.raises(TransicionNoPermitida):
            maquina_postulacion.transicionar(postulacion, destino, usuarios[actor])
        postulacion.refresh_from_db()
        assert postulacion.estado == origen


def test_no_existe_salto_de_borrador_a_cumple(usuarios, postulacion, checklist):
    with pytest.raises(TransicionNoPermitida, match="No se puede pasar"):
        maquina_postulacion.transicionar(postulacion, P.CUMPLE, usuarios["coordinador"])


def test_presentar_exige_documentos_obligatorios(beneficiario, postulacion, requisitos):
    DocumentoRequerido.objects.create(postulacion=postulacion, requisito=requisitos[0])
    with pytest.raises(TransicionNoPermitida, match="Faltan 1 documentos"):
        maquina_postulacion.transicionar(postulacion, P.PRESENTADA, beneficiario)


def test_presentar_exige_convocatoria_abierta(beneficiario, postulacion, checklist):
    convocatoria = postulacion.convocatoria
    convocatoria.fecha_cierre = datetime.date(2020, 1, 1)
    convocatoria.save()
    with pytest.raises(TransicionNoPermitida, match="no está abierta"):
        maquina_postulacion.transicionar(postulacion, P.PRESENTADA, beneficiario)


def test_presentar_registra_la_fecha(beneficiario, postulacion, checklist):
    resultado = maquina_postulacion.transicionar(postulacion, P.PRESENTADA, beneficiario)
    assert resultado.fecha_presentacion is not None


def test_cumple_exige_radicado(revisor, postulacion, checklist):
    _poner_estado(postulacion, P.EN_REVISION)
    with pytest.raises(TransicionNoPermitida, match="radicado"):
        maquina_postulacion.transicionar(postulacion, P.CUMPLE, revisor)


def test_cumple_exige_documentos_aprobados(revisor, postulacion, checklist):
    _radicar(postulacion)
    _poner_estado(postulacion, P.EN_REVISION)
    checklist.filter(pk=checklist.first().pk).update(estado=D.EN_REVISION)
    with pytest.raises(TransicionNoPermitida, match="sin aprobar"):
        maquina_postulacion.transicionar(postulacion, P.CUMPLE, revisor)


def test_subsanacion_exige_un_documento_observado(revisor, postulacion, checklist):
    _poner_estado(postulacion, P.EN_REVISION)
    with pytest.raises(TransicionNoPermitida, match="observados"):
        maquina_postulacion.transicionar(postulacion, P.SUBSANACION, revisor)
    checklist.filter(pk=checklist.first().pk).update(estado=D.SUBSANABLE)
    assert maquina_postulacion.transicionar(postulacion, P.SUBSANACION, revisor).estado == (
        P.SUBSANACION
    )


def test_el_sistema_cierra_subsanacion_vencida(postulacion, checklist):
    _poner_estado(postulacion, P.SUBSANACION)
    assert maquina_postulacion.transicionar(postulacion, P.NO_CUMPLE, None).estado == P.NO_CUMPLE


def test_el_sistema_no_hace_transiciones_de_personas(postulacion, checklist):
    with pytest.raises(TransicionNoPermitida):
        maquina_postulacion.transicionar(postulacion, P.PRESENTADA, None)


def test_usuario_inactivo_no_transiciona(beneficiario, postulacion, checklist):
    beneficiario.is_active = False
    beneficiario.save()
    with pytest.raises(TransicionNoPermitida):
        maquina_postulacion.transicionar(postulacion, P.PRESENTADA, beneficiario)


def test_estado_no_es_editable_en_formularios():
    assert not Postulacion._meta.get_field("estado").editable
    assert not DocumentoRequerido._meta.get_field("estado").editable


# (estado postulación, origen doc, destino doc, actores que sí pueden)
CASOS_DOCUMENTO = [
    (P.BORRADOR, D.PENDIENTE, D.EN_REVISION, {"dueno"}),
    (P.BORRADOR, D.REUTILIZADO, D.PENDIENTE, {"dueno"}),
    (P.EN_REVISION, D.EN_REVISION, D.CUMPLE, {"revisor", "coordinador"}),
    (P.EN_REVISION, D.EN_REVISION, D.SUBSANABLE, {"revisor", "coordinador"}),
    (P.CASO_DNP, D.REUTILIZADO, D.NO_CUMPLE, {"revisor", "coordinador"}),
    (P.SUBSANACION, D.SUBSANABLE, D.EN_REVISION, {"dueno"}),
]


@pytest.mark.parametrize(("estado_post", "origen", "destino", "permitidos"), CASOS_DOCUMENTO)
@pytest.mark.parametrize("actor", ACTORES)
def test_transiciones_de_documento_por_rol(
    usuarios, postulacion, checklist, estado_post, origen, destino, permitidos, actor
):
    _poner_estado(postulacion, estado_post)
    documento = checklist.first()
    _poner_estado(documento, origen)
    if actor in permitidos:
        assert maquina_documento.transicionar(documento, destino, usuarios[actor]).estado == destino
    else:
        with pytest.raises(TransicionNoPermitida):
            maquina_documento.transicionar(documento, destino, usuarios[actor])


def test_beneficiario_no_carga_si_la_postulacion_ya_se_presento(
    beneficiario, postulacion, checklist
):
    _poner_estado(postulacion, P.PRESENTADA)
    documento = checklist.first()
    _poner_estado(documento, D.PENDIENTE)
    with pytest.raises(TransicionNoPermitida, match="no admite"):
        maquina_documento.transicionar(documento, D.EN_REVISION, beneficiario)


def test_marcar_identidad_cambiada_quita_el_archivo(beneficiario, postulacion, checklist):
    documento = checklist.first()
    _poner_estado(documento, D.REUTILIZADO)
    resultado = maquina_documento.transicionar(documento, D.PENDIENTE, beneficiario)
    assert resultado.archivo is None
