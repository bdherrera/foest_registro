"""Portal del beneficiario: iniciar la postulación, cargar soportes y enviarla."""

import datetime

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from apps.nucleo.estados import TransicionNoPermitida
from apps.nucleo.models import Persona, RegistroAuditoria
from apps.postulaciones import servicios
from apps.postulaciones.estados import maquina_postulacion
from apps.postulaciones.models import (
    EstadoDocumento,
    EstadoPostulacion,
    Postulacion,
)
from tests.conftest import completar_formulario

PDF = b"%PDF-1.4 prueba"
pytestmark = pytest.mark.django_db


@pytest.fixture
def sesion(client, persona, beneficiario, convocatoria, requisitos):
    client.force_login(beneficiario)
    return client


def _iniciar(cliente) -> Postulacion:
    respuesta = cliente.post(reverse("portal:nueva"), {"beneficios": ["matricula"]})
    postulacion = Postulacion.objects.latest("creado_en")
    assert respuesta.url == reverse("portal:postulacion", args=[postulacion.pk])
    return postulacion


def _academicos(cliente, postulacion, datos=None):
    """Completa el formulario GE-F041 (antes eran solo los datos académicos)."""
    completar_formulario(postulacion)


def _enviar(cliente, postulacion, declaro=True):
    return cliente.post(
        reverse("portal:enviar", args=[postulacion.pk]), {"declaro": "on"} if declaro else {}
    )


def _cargar(cliente, documento, contenido=PDF, nombre="soporte.pdf"):
    return cliente.post(
        reverse("portal:cargar", args=[documento.pk]),
        {"archivo": SimpleUploadedFile(nombre, contenido)},
    )


def test_sin_postulaciones_va_directo_al_formulario(sesion, convocatoria):
    assert sesion.get(reverse("portal:inicio")).url == reverse("portal:empezar")
    contenido = sesion.get(reverse("portal:empezar")).content.decode()
    assert f"Postúlate a FOEST {convocatoria.periodo}" in contenido
    assert reverse("portal:nueva") in contenido
    assert "Primera vez" in contenido


def test_tras_iniciar_sigue_con_sus_datos(sesion):
    postulacion = _iniciar(sesion)
    pagina = sesion.get(reverse("portal:postulacion", args=[postulacion.pk]))
    assert pagina.status_code == 200
    assert sesion.get(reverse("portal:inicio")).status_code == 200


def test_sin_convocatoria_abierta_muestra_aviso(sesion, convocatoria):
    convocatoria.fecha_cierre = timezone.localdate() - datetime.timedelta(days=1)
    convocatoria.save()
    respuesta = sesion.get(reverse("portal:inicio"))
    assert respuesta.status_code == 200
    assert "no hay una convocatoria abierta" in respuesta.content.decode()
    assert sesion.get(reverse("portal:empezar")).url == reverse("portal:inicio")


def test_convocatoria_sin_regimen_muestra_aviso(sesion, convocatoria):
    from apps.convocatorias.models import Regimen

    Regimen.objects.update(vigente_desde="2099-1")
    contenido = sesion.get(reverse("portal:inicio")).content.decode()
    assert "todavía no está lista para recibir postulaciones" in contenido


def test_iniciar_crea_la_checklist_y_muestra_el_formulario_de_cargue(sesion):
    postulacion = _iniciar(sesion)
    assert postulacion.documentos.count() == 6
    url = reverse("portal:postulacion", args=[postulacion.pk])
    contenido = sesion.get(url + "?paso=documentos").content.decode()
    assert 'type="file"' in contenido
    assert "Revisar y enviar" in contenido


def test_la_postulacion_muestra_un_paso_a_la_vez(sesion):
    postulacion = _iniciar(sesion)
    url = reverse("portal:postulacion", args=[postulacion.pk])
    tarjetas = ('id="mis-datos"', 'id="academicos"', 'id="documentos"')
    # Sin paso en la dirección abre solo el primero que falta.
    contenido = sesion.get(url).content.decode()
    assert sum(t in contenido for t in tarjetas) == 1
    for paso, tarjeta in zip(("datos", "formulario", "documentos"), tarjetas, strict=True):
        contenido = sesion.get(f"{url}?paso={paso}").content.decode()
        assert [t for t in tarjetas if t in contenido] == [tarjeta]
        assert 'aria-current="step"' in contenido
    # Un paso desconocido abre el primero que falta.
    contenido = sesion.get(url + "?paso=otro").content.decode()
    assert sum(t in contenido for t in tarjetas) == 1


def test_despues_de_cargar_vuelve_al_paso_de_documentos(sesion):
    postulacion = _iniciar(sesion)
    respuesta = _cargar(sesion, postulacion.documentos.first())
    assert respuesta.status_code == 302
    assert respuesta["Location"].endswith("?paso=documentos")


def test_cargar_un_documento(sesion):
    postulacion = _iniciar(sesion)
    documento = postulacion.documentos.first()
    _cargar(sesion, documento)
    documento.refresh_from_db()
    assert documento.estado == EstadoDocumento.EN_REVISION
    assert documento.archivo is not None
    respuesta = sesion.get(reverse("portal:ver_archivo", args=[documento.archivo_id]))
    assert respuesta.status_code == 200
    assert respuesta["Content-Disposition"].startswith("inline")


def test_rechaza_archivos_que_no_son_pdf_ni_imagen(sesion):
    postulacion = _iniciar(sesion)
    documento = postulacion.documentos.first()
    respuesta = _cargar(sesion, documento, b"MZ ejecutable", "virus.pdf")
    documento.refresh_from_db()
    assert documento.archivo is None
    mensajes = [str(m) for m in respuesta.wsgi_request._messages]
    assert "Solo se aceptan archivos PDF, JPG o PNG" in mensajes


def _cargar_sin_recargar(cliente, documento, contenido=PDF, nombre="soporte.pdf"):
    return cliente.post(
        reverse("portal:cargar", args=[documento.pk]),
        {"archivo": SimpleUploadedFile(nombre, contenido, content_type="application/pdf")},
        headers={"accept": "application/json"},
    )


def test_cargar_sin_recargar_devuelve_solo_lo_que_cambia(sesion):
    postulacion = _iniciar(sesion)
    documento = postulacion.documentos.filter(requisito__obligatorio=True).first()
    respuesta = _cargar_sin_recargar(sesion, documento)
    datos = respuesta.json()
    assert datos["ok"]
    assert datos["mensaje"].startswith("Se cargó")
    assert set(datos["partes"]) == {
        f"documento-{documento.pk}",
        "pasos",
        "avance",
        "descargar-formulario",
    }
    assert "Ver soporte.pdf" in datos["partes"][f"documento-{documento.pk}"]
    assert "Reemplazar" in datos["partes"][f"documento-{documento.pk}"]
    assert "1 de " in datos["partes"]["avance"]
    # El mensaje ya se mostró: no debe repetirse en la siguiente página.
    pagina = sesion.get(reverse("portal:postulacion", args=[postulacion.pk]) + "?paso=documentos")
    assert "Se cargó" not in pagina.content.decode()


def test_cargar_sin_recargar_informa_el_error(sesion):
    documento = _iniciar(sesion).documentos.first()
    datos = _cargar_sin_recargar(sesion, documento, b"MZ ejecutable", "virus.pdf").json()
    assert not datos["ok"]
    assert datos["mensaje"]
    documento.refresh_from_db()
    assert documento.archivo is None


def test_no_envia_si_faltan_documentos(sesion):
    postulacion = _iniciar(sesion)
    _academicos(sesion, postulacion)
    _enviar(sesion, postulacion)
    postulacion.refresh_from_db()
    assert postulacion.estado == EstadoPostulacion.BORRADOR


def test_envia_con_todos_los_documentos_y_ya_no_permite_cargar(sesion):
    postulacion = _iniciar(sesion)
    _academicos(sesion, postulacion)
    for documento in postulacion.documentos.all():
        _cargar(sesion, documento)
    _enviar(sesion, postulacion)
    postulacion.refresh_from_db()
    assert postulacion.estado == EstadoPostulacion.PRESENTADA
    contenido = sesion.get(reverse("portal:postulacion", args=[postulacion.pk])).content.decode()
    assert 'type="file"' not in contenido


def test_otra_persona_no_ve_ni_carga_lo_ajeno(sesion, client, otro_beneficiario):
    postulacion = _iniciar(sesion)
    documento = postulacion.documentos.first()
    _cargar(sesion, documento)
    documento.refresh_from_db()
    Persona.objects.create(
        tipo_documento="CC",
        numero_documento="1000000009",
        nombres="Otra",
        apellidos="Persona",
        usuario=otro_beneficiario,
    )
    client.force_login(otro_beneficiario)
    assert client.get(reverse("portal:postulacion", args=[postulacion.pk])).status_code == 404
    assert client.get(reverse("portal:ver_archivo", args=[documento.archivo_id])).status_code == 404
    assert _cargar(client, postulacion.documentos.last()).status_code == 404


@pytest.mark.parametrize("estado", [EstadoPostulacion.NO_CUMPLE, EstadoPostulacion.RENUNCIA])
def test_si_no_cumplio_puede_postularse_otra_vez_en_la_misma_convocatoria(sesion, estado):
    anterior = _iniciar(sesion)
    Postulacion.objects.filter(pk=anterior.pk).update(estado=estado)
    contenido = sesion.get(reverse("portal:inicio")).content.decode()
    assert "puede presentar una nueva" in contenido
    sesion.post(reverse("portal:nueva"), {"beneficios": ["matricula"]})
    nueva = Postulacion.objects.exclude(pk=anterior.pk).get()
    assert nueva.estado == EstadoPostulacion.BORRADOR
    assert nueva.documentos.count() == 6


def test_con_una_postulacion_activa_no_se_crea_otra(sesion):
    primera = _iniciar(sesion)
    Postulacion.objects.filter(pk=primera.pk).update(estado=EstadoPostulacion.EN_REVISION)
    sesion.post(reverse("portal:nueva"), {"beneficios": ["matricula"]})
    assert Postulacion.objects.count() == 1
    assert "Postúlate a FOEST" not in sesion.get(reverse("portal:inicio")).content.decode()


# --- Radicado: lo registra el estudiante ------------------------------------------------------


def _enviada(sesion):
    postulacion = _iniciar(sesion)
    _academicos(sesion, postulacion)
    for documento in postulacion.documentos.all():
        _cargar(sesion, documento)
    _enviar(sesion, postulacion)
    postulacion.refresh_from_db()
    return postulacion


def _radicar(sesion, postulacion, numero="2026-ER-0099", fecha=None):
    fecha = fecha or timezone.localdate()
    return sesion.post(
        reverse("portal:radicado", args=[postulacion.pk]),
        {"numero_radicado": numero, "fecha_radicado": fecha.isoformat()},
    )


def test_el_estudiante_registra_su_radicado(sesion):
    postulacion = _enviada(sesion)
    pagina = sesion.get(reverse("portal:postulacion", args=[postulacion.pk])).content.decode()
    assert "Guardar radicado" in pagina
    _radicar(sesion, postulacion, "2026-er-0099")
    postulacion.refresh_from_db()
    assert postulacion.numero_radicado == "2026-ER-0099"
    assert RegistroAuditoria.objects.filter(accion="postulacion.radicado").exists()


def test_no_registra_radicado_en_borrador(sesion):
    postulacion = _iniciar(sesion)
    _radicar(sesion, postulacion)
    postulacion.refresh_from_db()
    assert postulacion.numero_radicado == ""


def test_rechaza_fecha_futura(sesion):
    postulacion = _enviada(sesion)
    _radicar(sesion, postulacion, fecha=timezone.localdate() + datetime.timedelta(days=1))
    postulacion.refresh_from_db()
    assert postulacion.numero_radicado == ""


def test_rechaza_radicado_repetido(sesion, convocatoria, regimen_2025):
    otra = Persona.objects.create(
        tipo_documento="CC", numero_documento="1000000055", nombres="Otra", apellidos="Persona"
    )
    Postulacion.objects.create(
        persona=otra,
        convocatoria=convocatoria,
        tramite="primera_vez",
        regimen=regimen_2025,
        numero_radicado="2026-ER-0099",
    )
    postulacion = _enviada(sesion)
    _radicar(sesion, postulacion, "2026-ER-0099")
    postulacion.refresh_from_db()
    assert postulacion.numero_radicado == ""


def test_subsanacion_da_quince_dias_habiles(convocatoria):
    assert convocatoria.dias_subsanacion == 15


# --- Mis datos, datos académicos y resumen ----------------------------------------------------


def test_mis_datos_muestra_la_identidad_y_guarda_el_contacto(sesion, persona):
    pagina = sesion.get(reverse("portal:mis_datos")).content.decode()
    assert persona.numero_documento in pagina
    respuesta = sesion.post(
        reverse("portal:mis_datos"),
        {
            "correo_1": "ana@ejemplo.com",
            "celular_1": "310 555 1234",
            "direccion": "Vereda La Esmeralda",
            "numero_documento": "999",  # se ignora: la identidad no se edita aquí
        },
    )
    assert respuesta.status_code == 302
    contacto = persona.contactos.get()
    assert contacto.celular_1 == "3105551234"
    assert contacto.direccion == "Vereda La Esmeralda"
    persona.refresh_from_db()
    assert persona.numero_documento == "1000000001"
    assert RegistroAuditoria.objects.filter(accion="contacto.actualizar").exists()


def test_mis_datos_rechaza_celular_invalido(sesion, persona):
    sesion.post(
        reverse("portal:mis_datos"),
        {"correo_1": "ana@ejemplo.com", "celular_1": "123", "direccion": "Calle 1"},
    )
    assert persona.contactos.get().celular_1 == "3000000001"


def test_el_error_sale_debajo_del_campo_que_esta_mal(sesion, persona):
    import re

    pagina = sesion.post(
        reverse("portal:mis_datos"),
        {"correo_1": "ana@ejemplo.com", "celular_1": "123", "direccion": "Calle 1"},
    ).content.decode()
    # El mensaje queda en el mismo párrafo que la casilla del celular, no antes ni en otro.
    parrafo = re.search(r'<p class="[^"]*campo-error[^"]*">(.*?)</p>', pagina, re.S)
    assert parrafo is not None
    assert 'name="celular_1"' in parrafo.group(1)
    assert "Escriba un número de 7 a 10 dígitos" in parrafo.group(1)
    assert 'class="errorlist"' not in pagina


def test_mis_datos_vuelve_a_la_postulacion(sesion):
    postulacion = _iniciar(sesion)
    respuesta = sesion.post(
        reverse("portal:mis_datos"),
        {
            "correo_1": "ana@ejemplo.com",
            "celular_1": "3105551234",
            "direccion": "Calle 1",
            "volver": str(postulacion.pk),
        },
    )
    assert respuesta.url == reverse("portal:postulacion", args=[postulacion.pk])


def test_sin_contacto_ni_datos_academicos_no_se_envia(sesion, persona):
    persona.contactos.all().delete()
    postulacion = _iniciar(sesion)
    for documento in postulacion.documentos.all():
        _cargar(sesion, documento)
    resumen = sesion.get(reverse("portal:resumen", args=[postulacion.pk])).content.decode()
    assert "Faltan sus datos de contacto" in resumen
    _enviar(sesion, postulacion)
    postulacion.refresh_from_db()
    assert postulacion.estado == EstadoPostulacion.BORRADOR


def test_sin_la_declaracion_no_se_envia(sesion):
    postulacion = _iniciar(sesion)
    _academicos(sesion, postulacion)
    for documento in postulacion.documentos.all():
        _cargar(sesion, documento)
    respuesta = _enviar(sesion, postulacion, declaro=False)
    assert respuesta.url == reverse("portal:resumen", args=[postulacion.pk])
    postulacion.refresh_from_db()
    assert postulacion.estado == EstadoPostulacion.BORRADOR


def test_resumen_muestra_todo_lo_que_se_envia(sesion):
    postulacion = _iniciar(sesion)
    _academicos(sesion, postulacion)
    resumen = sesion.get(reverse("portal:resumen", args=[postulacion.pk])).content.decode()
    assert "UNIVERSIDAD FICTICIA" in resumen
    assert "DERECHO" in resumen
    assert "3000000001" in resumen
    assert "Faltan 6 documentos obligatorios" in resumen


def test_el_menu_tiene_mis_datos(sesion):
    assert reverse("portal:mis_datos") in sesion.get(reverse("portal:empezar")).content.decode()


# --- Correcciones en la subsanación ---


@pytest.fixture
def en_subsanacion(sesion, revisor):
    """Postulación enviada, con un documento observado y los demás sin revisar."""
    postulacion = _iniciar(sesion)
    _academicos(sesion, postulacion)
    for documento in postulacion.documentos.all():
        _cargar(sesion, documento)
    _enviar(sesion, postulacion)
    postulacion.refresh_from_db()
    maquina_postulacion.transicionar(postulacion, EstadoPostulacion.EN_REVISION, revisor)
    observado = postulacion.documentos.get(requisito__tipo_documento__codigo="matricula")
    servicios.revisar_documento(observado, EstadoDocumento.SUBSANABLE, revisor, "Falta el sello")
    maquina_postulacion.transicionar(postulacion, EstadoPostulacion.SUBSANACION, revisor)
    postulacion.refresh_from_db()
    observado.refresh_from_db()
    return postulacion, observado


def test_puede_cambiar_la_correccion_antes_de_enviarla(sesion, en_subsanacion):
    postulacion, documento = en_subsanacion
    _cargar(sesion, documento, nombre="equivocado.pdf")
    pagina = sesion.get(reverse("portal:postulacion", args=[postulacion.pk])).content.decode()
    assert reverse("portal:cargar", args=[documento.pk]) in pagina
    _cargar(sesion, documento, nombre="correcto.pdf")
    documento.refresh_from_db()
    assert documento.archivo.nombre_original == "correcto.pdf"
    assert documento.archivo.version == 3
    assert documento.estado == EstadoDocumento.EN_REVISION


def test_despues_de_enviar_las_correcciones_ya_no_se_cambian(sesion, en_subsanacion):
    postulacion, documento = en_subsanacion
    _cargar(sesion, documento, nombre="correcto.pdf")
    sesion.post(reverse("portal:enviar", args=[postulacion.pk]))
    _cargar(sesion, documento, nombre="tarde.pdf")
    documento.refresh_from_db()
    assert documento.archivo.nombre_original == "correcto.pdf"


def test_en_subsanacion_no_se_cambia_lo_que_no_fue_observado(sesion, beneficiario, en_subsanacion):
    postulacion, observado = en_subsanacion
    otro = postulacion.documentos.exclude(pk=observado.pk).filter(archivo__isnull=False).first()
    antes = otro.archivo_id
    _cargar(sesion, otro, nombre="otro.pdf")
    with pytest.raises(servicios.ReglaIncumplida):
        servicios.cargar_archivo(otro, SimpleUploadedFile("otro.pdf", PDF), beneficiario)
    otro.refresh_from_db()
    assert otro.archivo_id == antes


def test_otra_persona_no_cambia_una_correccion(sesion, en_subsanacion, otro_beneficiario):
    _, documento = en_subsanacion
    _cargar(sesion, documento, nombre="correcto.pdf")
    documento.refresh_from_db()
    with pytest.raises(TransicionNoPermitida):
        servicios.cargar_archivo(documento, SimpleUploadedFile("ajeno.pdf", PDF), otro_beneficiario)
