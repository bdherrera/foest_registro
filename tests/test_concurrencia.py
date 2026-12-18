"""Peticiones simultáneas: doble clic, dos pestañas o dos personas a la vez.

Corren dos hilos con conexiones propias a PostgreSQL. En SQLite no aplican (no hay bloqueo
por fila), así que se omiten.
"""

import threading

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, connections
from django.utils import timezone

from apps.nucleo.models import Persona
from apps.postulaciones import servicios
from apps.postulaciones.models import (
    Archivo,
    EstadoDocumento,
    EstadoPostulacion,
    Postulacion,
)
from tests.conftest import crear_usuario

pytestmark = [
    pytest.mark.django_db(transaction=True, serialized_rollback=True),
    pytest.mark.skipif(
        connection.vendor != "postgresql", reason="El bloqueo por fila requiere PostgreSQL"
    ),
]


def _a_la_vez(*funciones):
    """Ejecuta las funciones en hilos que arrancan juntos. Devuelve resultados o excepciones."""
    barrera = threading.Barrier(len(funciones))
    resultados: list = [None] * len(funciones)

    def correr(i, funcion):
        try:
            barrera.wait()
            resultados[i] = funcion()
        except Exception as error:  # noqa: BLE001 - se devuelve para revisarla en la prueba
            resultados[i] = error
        finally:
            connections.close_all()

    hilos = [threading.Thread(target=correr, args=(i, f)) for i, f in enumerate(funciones)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join(timeout=30)
    return resultados


def test_doble_clic_en_iniciar_crea_una_sola_postulacion(persona, convocatoria, requisitos):
    resultados = _a_la_vez(
        lambda: servicios.crear_postulacion(persona, convocatoria, ["matricula"]),
        lambda: servicios.crear_postulacion(persona, convocatoria, ["matricula"]),
    )
    assert all(isinstance(r, Postulacion) for r in resultados), resultados
    assert resultados[0].pk == resultados[1].pk
    assert Postulacion.objects.filter(persona=persona).count() == 1


def test_dos_cargas_simultaneas_numeran_versiones_distintas(
    persona, beneficiario, convocatoria, requisitos
):
    postulacion = servicios.crear_postulacion(persona, convocatoria, ["matricula"])
    documento = postulacion.documentos.get(requisito__tipo_documento__codigo="matricula")

    def cargar(nombre):
        return lambda: servicios.cargar_archivo(
            documento, SimpleUploadedFile(nombre, b"%PDF-1.4 prueba"), beneficiario
        )

    resultados = _a_la_vez(cargar("a.pdf"), cargar("b.pdf"))
    assert not any(isinstance(r, Exception) for r in resultados), resultados
    versiones = sorted(
        Archivo.objects.filter(persona=persona, tipo_documento__codigo="matricula").values_list(
            "version", flat=True
        )
    )
    assert versiones == [1, 2]
    documento.refresh_from_db()
    assert documento.estado == EstadoDocumento.EN_REVISION


def test_el_mismo_radicado_a_la_vez_queda_en_una_sola_postulacion(
    persona, beneficiario, convocatoria, regimen_2025
):
    otro = crear_usuario("tercero@ejemplo.com")
    otra = Persona.objects.create(
        tipo_documento="CC",
        numero_documento="1000000077",
        nombres="Otra",
        apellidos="Persona",
        usuario=otro,
    )
    postulaciones = [
        Postulacion.objects.create(
            persona=p,
            convocatoria=convocatoria,
            tramite="primera_vez",
            regimen=regimen_2025,
            estado=EstadoPostulacion.PRESENTADA,
        )
        for p in (persona, otra)
    ]
    hoy = timezone.localdate()

    def radicar(postulacion, usuario):
        return lambda: servicios.registrar_radicado(postulacion, "2026-ER-0500", hoy, usuario)

    resultados = _a_la_vez(radicar(postulaciones[0], beneficiario), radicar(postulaciones[1], otro))
    errores = [r for r in resultados if isinstance(r, Exception)]
    assert len(errores) == 1, resultados
    assert isinstance(errores[0], servicios.ReglaIncumplida)
    assert Postulacion.objects.filter(numero_radicado="2026-ER-0500").count() == 1


def test_no_se_edita_una_postulacion_ya_enviada(postulacion):
    Postulacion.objects.filter(pk=postulacion.pk).update(estado=EstadoPostulacion.PRESENTADA)
    # El objeto en memoria todavía dice borrador (otra pestaña); manda lo que hay en la base.
    assert postulacion.estado == EstadoPostulacion.BORRADOR
    with pytest.raises(servicios.ReglaIncumplida):
        servicios.cambiar_beneficios(postulacion, ["matricula"])
