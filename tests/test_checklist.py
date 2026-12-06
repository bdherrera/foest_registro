"""Trámite y régimen propuestos, checklist y reutilización de archivos."""

import datetime

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.convocatorias.models import Convocatoria, EstadoConvocatoria, Tramite
from apps.nucleo.estados import TransicionNoPermitida
from apps.postulaciones import servicios
from apps.postulaciones.estados import maquina_documento
from apps.postulaciones.models import (
    Archivo,
    BeneficioSolicitado,
    DocumentoRequerido,
    EstadoDocumento,
    EstadoPostulacion,
    Postulacion,
    ResultadoBeneficio,
)

D = EstadoDocumento
PDF = b"%PDF-1.4 prueba"


def _convocatoria(periodo, abierta=False):
    return Convocatoria.objects.create(
        periodo=periodo,
        fecha_apertura=datetime.date(2000, 1, 1),
        fecha_cierre=datetime.date(2000, 1, 2),
        estado=EstadoConvocatoria.CERRADA if not abierta else EstadoConvocatoria.ABIERTA,
    )


def _historica(persona, periodo, regimen, aprobada=True, tipos=None):
    """Postulación anterior con beneficio y, si se pide, archivos aprobados."""
    postulacion = Postulacion.objects.create(
        persona=persona,
        convocatoria=_convocatoria(periodo),
        tramite=Tramite.PRIMERA_VEZ,
        regimen=regimen,
        importada=True,
    )
    Postulacion.objects.filter(pk=postulacion.pk).update(estado=EstadoPostulacion.CUMPLE)
    beneficio = BeneficioSolicitado.objects.create(postulacion=postulacion, tipo="matricula")
    BeneficioSolicitado.objects.filter(pk=beneficio.pk).update(
        resultado=ResultadoBeneficio.APROBADO if aprobada else ResultadoBeneficio.NO_APROBADO
    )
    for tipo in tipos or []:
        requisito = regimen.requisitos.get(
            tramite=Tramite.PRIMERA_VEZ, tipo_documento=tipo, beneficio=""
        )
        archivo = Archivo.objects.create(
            persona=persona,
            tipo_documento=tipo,
            archivo=f"personas/x/{tipo.codigo}/a.pdf",
            nombre_original="a.pdf",
            tipo_mime="application/pdf",
            tamano=10,
            sha256="0" * 64,
        )
        DocumentoRequerido.objects.create(
            postulacion=postulacion, requisito=requisito, archivo=archivo, estado=D.CUMPLE
        )
    return postulacion


# --- Periodos y régimen ---


@pytest.mark.parametrize(
    ("periodo", "anterior"), [("2026-1", "2025-2"), ("2026-2", "2026-1"), ("2000-1", "1999-2")]
)
def test_periodo_anterior(periodo, anterior):
    assert servicios.periodo_anterior(periodo) == anterior


@pytest.mark.django_db
def test_regimen_vigente(regimen_2016, regimen_2023, regimen_2025):
    assert servicios.regimen_vigente("2026-1") == regimen_2025
    assert servicios.regimen_vigente("2025-2") == regimen_2023
    assert servicios.regimen_vigente("2023-2") == regimen_2016


@pytest.mark.django_db
def test_propone_primera_vez_sin_historial(persona, convocatoria, regimen_2023, regimen_2025):
    propuesta = servicios.proponer_tramite(persona, convocatoria)
    assert propuesta.tramite == Tramite.PRIMERA_VEZ
    assert propuesta.regimen == regimen_2025


@pytest.mark.django_db
def test_beneficio_no_aprobado_no_cuenta(persona, convocatoria, regimen_2023, regimen_2025):
    _historica(persona, "2025-2", regimen_2023, aprobada=False)
    assert servicios.proponer_tramite(persona, convocatoria).tramite == Tramite.PRIMERA_VEZ


@pytest.mark.django_db
def test_propone_renovacion_con_el_regimen_de_ingreso(
    persona, convocatoria, regimen_2023, regimen_2025
):
    _historica(persona, "2025-2", regimen_2023)
    propuesta = servicios.proponer_tramite(persona, convocatoria)
    assert propuesta.tramite == Tramite.RENOVACION
    assert propuesta.regimen == regimen_2023


@pytest.mark.django_db
def test_propone_reintegro_que_conserva_regimen(persona, convocatoria, regimen_2023, regimen_2025):
    _historica(persona, "2024-2", regimen_2023)
    propuesta = servicios.proponer_tramite(persona, convocatoria)
    assert propuesta.tramite == Tramite.REINTEGRO
    assert propuesta.regimen == regimen_2023


@pytest.mark.django_db
def test_reintegro_sin_amparo_toma_el_regimen_vigente(
    persona, convocatoria, regimen_2016, regimen_2025
):
    regimen_2016.amparado_en_reintegro = False
    regimen_2016.save()
    _historica(persona, "2022-1", regimen_2016)
    propuesta = servicios.proponer_tramite(persona, convocatoria)
    assert propuesta.tramite == Tramite.REINTEGRO
    assert propuesta.regimen == regimen_2025


# --- Checklist ---


def _estados(postulacion):
    return {
        d.requisito.tipo_documento.codigo: d.estado
        for d in postulacion.documentos.select_related("requisito__tipo_documento")
    }


@pytest.mark.django_db
def test_primera_vez_pide_todo(persona, convocatoria, requisitos):
    postulacion = servicios.crear_postulacion(persona, convocatoria, ["matricula"])
    assert _estados(postulacion) == {
        c: D.PENDIENTE for c in ("diploma", "icfes", "cedula", "sisben", "matricula", "pagare")
    }


@pytest.mark.django_db
def test_renovacion_reutiliza_permanentes_e_identidad(
    persona, convocatoria, requisitos, tipos, regimen_2023
):
    _historica(
        persona,
        "2025-2",
        regimen_2023,
        tipos=[tipos[c] for c in ("diploma", "icfes", "cedula", "matricula", "pagare")],
    )
    postulacion = servicios.crear_postulacion(persona, convocatoria, ["matricula"])
    assert postulacion.tramite == Tramite.RENOVACION
    estados = _estados(postulacion)
    assert estados["diploma"] == estados["icfes"] == estados["cedula"] == D.REUTILIZADO
    # Los documentos del periodo siempre se piden de nuevo.
    assert estados["matricula"] == estados["pagare"] == estados["sisben"] == D.PENDIENTE


@pytest.mark.django_db
def test_documento_con_vigencia_se_reutiliza_solo_si_sigue_vigente(
    persona, convocatoria, requisitos, tipos, regimen_2023
):
    anterior = _historica(persona, "2025-2", regimen_2023, tipos=[tipos["sisben"]])
    postulacion = servicios.crear_postulacion(persona, convocatoria, ["matricula"])
    assert _estados(postulacion)["sisben"] == D.REUTILIZADO

    hace_dos_anios = datetime.datetime(2024, 1, 1, tzinfo=datetime.UTC)
    Archivo.objects.filter(persona=persona, tipo_documento=tipos["sisben"]).update(
        creado_en=hace_dos_anios
    )
    postulacion.documentos.all().delete()
    servicios.generar_checklist(postulacion)
    assert _estados(postulacion)["sisben"] == D.PENDIENTE
    assert anterior.documentos.exists()


@pytest.mark.django_db
def test_transporte_agrega_certificado_bancario_y_se_quita_al_desistir(
    persona, convocatoria, requisitos
):
    postulacion = servicios.crear_postulacion(persona, convocatoria, ["matricula", "transporte"])
    assert "cuenta" in _estados(postulacion)
    servicios.cambiar_beneficios(postulacion, ["matricula"])
    assert "cuenta" not in _estados(postulacion)
    assert set(postulacion.beneficios.values_list("tipo", flat=True)) == {"matricula"}


@pytest.mark.django_db
def test_recalcular_conserva_lo_cargado(beneficiario, persona, convocatoria, requisitos):
    postulacion = servicios.crear_postulacion(persona, convocatoria, ["matricula"])
    documento = postulacion.documentos.get(requisito__tipo_documento__codigo="matricula")
    servicios.cargar_archivo(documento, SimpleUploadedFile("m.pdf", PDF), beneficiario)
    servicios.cambiar_beneficios(postulacion, ["matricula", "transporte"])
    documento.refresh_from_db()
    assert documento.estado == D.EN_REVISION
    assert documento.archivo is not None


@pytest.mark.django_db
def test_no_se_crea_postulacion_con_convocatoria_cerrada(persona, requisitos, regimen_2025):
    with pytest.raises(servicios.ReglaIncumplida):
        servicios.crear_postulacion(persona, _convocatoria("2026-1"), ["matricula"])


@pytest.mark.django_db
def test_crear_dos_veces_devuelve_la_misma(persona, convocatoria, requisitos):
    primera = servicios.crear_postulacion(persona, convocatoria, ["matricula"])
    assert servicios.crear_postulacion(persona, convocatoria, ["matricula"]) == primera


@pytest.mark.django_db
def test_no_se_cambian_beneficios_despues_de_enviar(persona, convocatoria, requisitos):
    postulacion = servicios.crear_postulacion(persona, convocatoria, ["matricula"])
    Postulacion.objects.filter(pk=postulacion.pk).update(estado=EstadoPostulacion.PRESENTADA)
    postulacion.refresh_from_db()
    with pytest.raises(servicios.ReglaIncumplida):
        servicios.cambiar_beneficios(postulacion, ["transporte"])


@pytest.mark.django_db
def test_cedula_cambiada_vuelve_a_pedirse(
    beneficiario, persona, convocatoria, requisitos, tipos, regimen_2023
):
    _historica(persona, "2025-2", regimen_2023, tipos=[tipos["cedula"]])
    postulacion = servicios.crear_postulacion(persona, convocatoria, ["matricula"])
    cedula = postulacion.documentos.get(requisito__tipo_documento__codigo="cedula")
    assert cedula.estado == D.REUTILIZADO
    cedula = maquina_documento.transicionar(cedula, D.PENDIENTE, beneficiario)
    assert cedula.estado == D.PENDIENTE
    assert cedula.archivo is None


# --- Cargue de archivos ---


@pytest.fixture
def documento(persona, convocatoria, requisitos):
    postulacion = servicios.crear_postulacion(persona, convocatoria, ["matricula"])
    return postulacion.documentos.get(requisito__tipo_documento__codigo="matricula")


@pytest.mark.django_db
def test_cargar_archivo_guarda_huella_y_pasa_a_revision(beneficiario, documento):
    documento = servicios.cargar_archivo(documento, SimpleUploadedFile("m.pdf", PDF), beneficiario)
    assert documento.estado == D.EN_REVISION
    archivo = documento.archivo
    assert archivo.tipo_mime == "application/pdf"
    assert len(archivo.sha256) == 64
    assert archivo.archivo.name.startswith(
        f"personas/{documento.postulacion.persona_id}/matricula/"
    )
    assert "1000000001" not in archivo.archivo.name


@pytest.mark.django_db
def test_reemplazar_antes_de_enviar_crea_version_nueva(beneficiario, documento):
    servicios.cargar_archivo(documento, SimpleUploadedFile("a.pdf", PDF), beneficiario)
    documento.refresh_from_db()
    documento = servicios.cargar_archivo(documento, SimpleUploadedFile("b.pdf", PDF), beneficiario)
    assert documento.archivo.version == 2
    assert Archivo.objects.filter(persona=documento.postulacion.persona).count() == 2


@pytest.mark.django_db
def test_rechaza_archivo_que_no_es_pdf_ni_imagen(beneficiario, documento):
    with pytest.raises(servicios.ReglaIncumplida, match="PDF, JPG o PNG"):
        servicios.cargar_archivo(
            documento, SimpleUploadedFile("virus.pdf", b"MZ\x90\x00"), beneficiario
        )


@pytest.mark.django_db
def test_rechaza_archivo_grande(beneficiario, documento):
    grande = SimpleUploadedFile("g.pdf", PDF + b"0" * servicios.TAMANO_MAXIMO)
    with pytest.raises(servicios.ReglaIncumplida, match="10 MB"):
        servicios.cargar_archivo(documento, grande, beneficiario)


@pytest.mark.django_db
def test_otro_beneficiario_no_carga_documentos_ajenos(otro_beneficiario, documento):
    with pytest.raises(TransicionNoPermitida):
        servicios.cargar_archivo(documento, SimpleUploadedFile("m.pdf", PDF), otro_beneficiario)
