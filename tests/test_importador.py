"""Importador de bases históricas. Solo libros ficticios creados en la prueba."""

import datetime
from decimal import Decimal

import openpyxl
import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.convocatorias.models import Convocatoria, EstadoConvocatoria, TipoBeneficio, Tramite
from apps.nucleo.acceso import persona_por_correo
from apps.nucleo.models import Persona
from apps.postulaciones import importador as imp
from apps.postulaciones.models import EstadoPostulacion, Postulacion
from apps.postulaciones.servicios import proponer_tramite

ENCABEZADOS = [
    "TIPO DE DOCUMENTO",
    "NÚMERO DE DOCUMENTO",
    "PRIMER APELLIDO",
    "SEGUNDO APELLIDO",
    "PRIMER NOMBRE",
    "SEGUNDO NOMBRE",
    "CORREO ELECTRÓNICO 1",
    "TIPO DE POSTULACIÓN",
    "INCENTIVO",
    "SUBSIDIO Y/O APOYOS",
    "RESULTADO INCENTIVO",
    "RESULTADO SUBSIDIO",
    "PROGRAMA",
    "SEMESTRE",
    "PROMEDIO",
    "NORMATIVIDAD",
]
FILAS = [
    [
        "CC",
        "1.900.000.001",
        "PEREZ",
        "GOMEZ",
        "LUISA",
        "",
        "luisa@ejemplo.com",
        "RENOVACIÓN",
        "LINEA MATRICULA",
        "TRANSPORTE",
        "APROBADO",
        "NO APROBADO",
        "INGENIERIA",
        "IV",
        "4,2",
        "ACUERDO 023 DE 2025",
    ],
    [
        "TI",
        "1900000002",
        "RUIZ",
        "",
        "MARIO",
        "",
        "correo-malo",
        "PRIMERA VEZ",
        "LINEA MATRICULA",
        "",
        "NO CUMPLE",
        "",
        "DERECHO",
        "1",
        "",
        "",
    ],
    [None] * len(ENCABEZADOS),
]

pytestmark = pytest.mark.django_db


def _libro(ruta, filas=FILAS, titulo_extra=True):
    libro = openpyxl.Workbook()
    hoja = libro.active
    hoja.title = "BASE DE DATOS"
    hoja.append(["CONVOCATORIA FOEST"])  # título encima de los encabezados
    hoja.append(ENCABEZADOS)
    for fila in filas:
        hoja.append(fila)
    sisben = libro.create_sheet("SISBEN 2019")
    sisben.append(ENCABEZADOS)
    sisben.append(
        ["CC", "1900000099", "NO", "", "LEER", "", "", "", "", "", "", "", "", "", "", ""]
    )
    libro.save(ruta)
    return ruta


# --- Limpieza de valores ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("15/03/2004", datetime.date(2004, 3, 15)),
        ("03/25/2004", datetime.date(2004, 3, 25)),
        ("2004-03-15", datetime.date(2004, 3, 15)),
        (38061, datetime.date(2004, 3, 15)),
        ("sin fecha", None),
    ],
)
def test_fechas(valor, esperado):
    assert imp.fecha(valor) == esperado


def test_valores_numericos():
    assert imp.decimal("$ 1.234.567") == Decimal("1234567.00")
    assert imp.decimal("1.234.567,5") == Decimal("1234567.50")
    assert imp.porcentaje(0.25) == Decimal("25.00")
    assert imp.porcentaje("50%") == Decimal("50.00")
    assert imp.promedio("4,2") == Decimal("4.20")
    assert imp.promedio(84) == Decimal("4.20")
    assert imp.semestre("IV") == 4
    assert imp.semestre("13") is None


def test_textos_y_resultados():
    assert imp.documento("1.900.000.001") == "1900000001"
    assert imp.correo(" Ana@Ejemplo.com ") == "ana@ejemplo.com"
    assert imp.correo("ana@") == ""
    assert imp.celular("3105663280-3155756153") == "3105663280"
    assert imp.separar_nombre("RODRIGUEZ ASPRILLA JEIMY CAROLAIN") == (
        "JEIMY CAROLAIN",
        "RODRIGUEZ ASPRILLA",
    )
    assert imp.resultado("Aprobado") == EstadoPostulacion.CUMPLE
    assert imp.resultado("NO APROBADO") == EstadoPostulacion.NO_CUMPLE
    assert imp.resultado("Renunció") == EstadoPostulacion.RENUNCIA
    assert imp.resultado("otro texto") is None


def test_encabezados_con_tildes_y_espacios():
    columnas = imp.mapear_columnas(ENCABEZADOS)
    assert columnas["numero"] == 1
    assert columnas["correo1"] == 6
    assert "resultado_estado" not in columnas


def test_periodo_desde_nombre():
    assert imp.periodo_desde_nombre("16. BASE FOEST 2025 - 2.xlsx") == "2025-2"
    assert imp.periodo_desde_nombre("base.xlsx") is None


def test_lee_la_hoja_base_y_nunca_la_del_sisben(tmp_path):
    hoja, fila, _, registros = imp.leer_libro(_libro(tmp_path / "BASE 2025-2.xlsx"))
    assert (hoja, fila) == ("BASE DE DATOS", 2)
    assert [r.numero_documento for r in registros] == ["1900000001", "1900000002"]
    luisa, mario = registros
    assert luisa.tramite == Tramite.RENOVACION
    assert luisa.estado == EstadoPostulacion.CUMPLE
    assert luisa.resultado_por_beneficio == {
        TipoBeneficio.MATRICULA: EstadoPostulacion.CUMPLE,
        TipoBeneficio.TRANSPORTE: EstadoPostulacion.NO_CUMPLE,
    }
    assert mario.correo_1 == ""
    assert mario.tipo_documento == "TI"


def test_archivo_ilegible(tmp_path):
    ruta = tmp_path / "cifrado 2019-1.xlsx"
    ruta.write_bytes(b"no es un excel")
    with pytest.raises(imp.ArchivoIlegible):
        imp.leer_libro(ruta)


# --- Comando ---------------------------------------------------------------------------------


def test_importa_y_se_puede_repetir_sin_duplicar(tmp_path):
    ruta = _libro(tmp_path / "BASE 2025-2.xlsx")
    call_command("importar_bases_historicas", str(ruta))
    call_command("importar_bases_historicas", str(ruta))

    assert Persona.objects.count() == 2
    assert not Persona.objects.filter(numero_documento="1900000099").exists()
    luisa = Postulacion.objects.get(persona__numero_documento="1900000001")
    assert luisa.importada
    assert luisa.estado == EstadoPostulacion.CUMPLE
    assert luisa.regimen.codigo == "023/2025"
    assert luisa.convocatoria.estado == EstadoConvocatoria.CERRADA
    assert luisa.datos_academicos.semestre == 4
    resultados = dict(luisa.beneficios.values_list("tipo", "resultado"))
    assert resultados == {"matricula": "aprobado", "transporte": "no_aprobado"}
    assert Postulacion.objects.count() == 2
    assert Persona.objects.get(numero_documento="1900000001").contactos.count() == 1


def test_simular_no_guarda_nada(tmp_path):
    call_command(
        "importar_bases_historicas", str(_libro(tmp_path / "BASE 2025-2.xlsx")), "--simular"
    )
    assert Persona.objects.count() == 0
    assert Postulacion.objects.count() == 0


def test_no_toca_postulaciones_de_la_plataforma(tmp_path, persona, regimen_2025):
    convocatoria = Convocatoria.objects.create(
        periodo="2025-2",
        fecha_apertura=datetime.date(2025, 5, 1),
        fecha_cierre=datetime.date(2025, 8, 31),
        estado=EstadoConvocatoria.CERRADA,
    )
    propia = Postulacion.objects.create(
        persona=persona,
        convocatoria=convocatoria,
        tramite=Tramite.PRIMERA_VEZ,
        regimen=regimen_2025,
    )
    fila = list(FILAS[0])
    fila[1] = persona.numero_documento
    fila[4] = "OTRO NOMBRE"
    call_command("importar_bases_historicas", str(_libro(tmp_path / "BASE 2025-2.xlsx", [fila])))
    propia.refresh_from_db()
    persona.refresh_from_db()
    assert not propia.importada
    assert propia.estado == EstadoPostulacion.BORRADOR
    assert persona.nombres == "Ana"
    assert Postulacion.objects.filter(persona=persona).count() == 1


def test_aprobado_en_la_base_se_propone_como_renovacion(tmp_path, regimen_2025):
    call_command("importar_bases_historicas", str(_libro(tmp_path / "BASE 2025-2.xlsx")))
    hoy = timezone.localdate()
    abierta = Convocatoria.objects.create(
        periodo="2026-1",
        fecha_apertura=hoy - datetime.timedelta(days=5),
        fecha_cierre=hoy + datetime.timedelta(days=5),
        estado=EstadoConvocatoria.ABIERTA,
    )
    luisa = Persona.objects.get(numero_documento="1900000001")
    mario = Persona.objects.get(numero_documento="1900000002")
    assert proponer_tramite(luisa, abierta).tramite == Tramite.RENOVACION
    assert proponer_tramite(mario, abierta).tramite == Tramite.PRIMERA_VEZ


def test_el_correo_de_la_base_permite_entrar_sin_llenar_de_nuevo(tmp_path):
    call_command("importar_bases_historicas", str(_libro(tmp_path / "BASE 2025-2.xlsx")))
    assert persona_por_correo("LUISA@ejemplo.com").numero_documento == "1900000001"


def test_periodo_explicito_y_archivo_sin_periodo(tmp_path, capsys):
    ruta = _libro(tmp_path / "base oficial.xlsx")
    call_command("importar_bases_historicas", str(ruta))
    assert Postulacion.objects.count() == 0
    call_command("importar_bases_historicas", str(ruta), "--periodo", "2026-1")
    assert set(Postulacion.objects.values_list("convocatoria__periodo", flat=True)) == {"2026-1"}
