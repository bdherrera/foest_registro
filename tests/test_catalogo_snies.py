"""Carga del catálogo SNIES desde el gestor (solo el coordinador)."""

import io

import openpyxl
import pytest
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.catalogos import snies
from apps.catalogos.models import CargaSnies, EstadoCarga, Programa
from apps.gestor import vistas_catalogo
from apps.nucleo.models import RegistroAuditoria
from apps.postulaciones import cargue_seguro

pytestmark = pytest.mark.django_db
URL_CARGAR = "gestor:cargar_catalogo"


def _excel(cantidad: int = 3, hoja: str = "Programas", titulos: int = 0, columnas=None) -> bytes:
    libro = openpyxl.Workbook()
    pagina = libro.active
    pagina.title = hoja
    for _ in range(titulos):
        pagina.append(["Listado de programas"])
    columnas = columnas or list(snies.COLUMNAS.values())
    pagina.append(columnas)
    for i in range(cantidad):
        fila = {
            "NOMBRE INSTITUCION": "UNIVERSIDAD FICTICIA",
            "CODIGO SNIES DEL PROGRAMA": 100 + i,
            "NOMBRE DEL PROGRAMA": f"PROGRAMA {i}",
            "ESTADO PROGRAMA": "Activo",
            "NIVEL DE FORMACION": "Universitario",
            "NIVEL ACADEMICO": "Pregrado",
        }
        pagina.append([fila.get(c, "") for c in columnas])
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def _subir(client, contenido, nombre="Programas.xlsx"):
    archivo = SimpleUploadedFile(nombre, contenido)
    return client.post(reverse(URL_CARGAR), {"archivo": archivo}, follow=True)


@pytest.fixture
def sesion(client, coordinador):
    client.force_login(coordinador)
    return client


def test_el_coordinador_carga_el_listado(sesion, django_capture_on_commit_callbacks):
    assert "El catálogo está vacío" in sesion.get(reverse("gestor:catalogo")).content.decode()
    with django_capture_on_commit_callbacks(execute=True):
        _subir(sesion, _excel())
    carga = CargaSnies.objects.get()
    assert carga.estado == EstadoCarga.LISTA
    assert "3 programas nuevos" in carga.mensaje
    assert not carga.archivo  # el Excel no se conserva
    assert default_storage.listdir("catalogos/snies")[1] == []
    assert Programa.objects.filter(activo=True).count() == 3
    assert RegistroAuditoria.objects.filter(accion="catalogo.cargar_snies").count() == 1
    assert "3 programas nuevos" in sesion.get(reverse("gestor:catalogo")).content.decode()


@pytest.mark.parametrize("actor", ["dueno", "revisor", "administrador"])
def test_los_demas_roles_no_cargan_el_catalogo(client, usuarios, actor):
    client.force_login(usuarios[actor])
    assert client.get(reverse("gestor:catalogo")).status_code == 403
    assert _subir(client, _excel()).status_code == 403
    assert not CargaSnies.objects.exists()


def test_el_boton_solo_le_sale_al_coordinador(client, revisor, coordinador):
    enlace = reverse("gestor:catalogo")
    client.force_login(revisor)
    assert enlace not in client.get(reverse("gestor:bandeja")).content.decode()
    client.force_login(coordinador)
    assert enlace in client.get(reverse("gestor:bandeja")).content.decode()


@pytest.mark.parametrize(
    ("nombre", "contenido"), [("lista.pdf", b"%PDF-1.4"), ("lista.xlsx", b"no es un excel")]
)
def test_rechaza_lo_que_no_es_excel(sesion, nombre, contenido):
    assert "archivo de Excel" in _subir(sesion, contenido, nombre).content.decode()
    assert not CargaSnies.objects.exists()


@pytest.mark.parametrize(
    ("contenido", "mensaje"),
    [
        (_excel(columnas=["NOMBRE", "CIUDAD"]), "Ninguna hoja tiene las columnas"),
        (_excel(cantidad=0), "ningún programa activo"),
        (b"PK\x03\x04 roto", "No se pudo abrir"),
        (_excel(cantidad=1), "Parece incompleto"),
    ],
)
def test_un_listado_equivocado_no_cambia_nada(
    sesion, django_capture_on_commit_callbacks, contenido, mensaje
):
    snies.importar(io.BytesIO(_excel(cantidad=4)))
    with django_capture_on_commit_callbacks(execute=True):
        _subir(sesion, contenido)
    carga = CargaSnies.objects.get()
    assert carga.estado == EstadoCarga.FALLIDA
    assert mensaje in carga.mensaje
    assert Programa.objects.filter(activo=True).count() == 4


def test_no_admite_dos_cargas_a_la_vez(sesion, coordinador):
    CargaSnies.objects.create(nombre_original="a.xlsx", subido_por=coordinador)
    assert "Ya hay una carga en proceso" in _subir(sesion, _excel()).content.decode()
    assert CargaSnies.objects.count() == 1


def test_si_la_cola_no_responde_queda_como_fallida(
    sesion, monkeypatch, django_capture_on_commit_callbacks
):
    def caida(*_args):
        raise ConnectionError

    monkeypatch.setattr(vistas_catalogo.importar_snies, "delay", caida)
    with django_capture_on_commit_callbacks(execute=True):
        _subir(sesion, _excel())
    assert CargaSnies.objects.get().estado == EstadoCarga.FALLIDA


def test_pasa_por_el_antivirus(sesion, monkeypatch):
    def infectado(_contenido):
        raise cargue_seguro.ArchivoRechazado("El antivirus encontró un problema")

    monkeypatch.setattr(cargue_seguro, "escanear", infectado)
    assert "El antivirus encontró un problema" in _subir(sesion, _excel()).content.decode()
    assert not CargaSnies.objects.exists()


def test_encuentra_las_columnas_en_otra_hoja_y_con_titulos_arriba():
    resultado = snies.importar(io.BytesIO(_excel(hoja="Hoja1", titulos=3)))
    assert resultado.nuevos == 3


def test_descarga_los_programas_cargados_y_se_pueden_volver_a_cargar(sesion):
    niveles = ["Formación técnica profesional", "Tecnológico", "Universitario", "Maestría"]
    snies.importar(io.BytesIO(_excel(cantidad=5)))
    for programa, nivel in zip(Programa.objects.order_by("snies"), niveles, strict=False):
        programa.nivel = snies.nivel_de(nivel, "")
        programa.municipio = "Tocancipá"
        programa.save()
    Programa.objects.filter(snies="104").update(activo=False)
    antes = list(Programa.objects.order_by("snies").values("snies", "nombre", "nivel", "municipio"))

    respuesta = sesion.get(reverse("gestor:descargar_catalogo"))
    assert ".xlsx" in respuesta["Content-Disposition"]
    hoja = openpyxl.load_workbook(io.BytesIO(respuesta.content))["Programas"]
    codigos = [fila[1] for fila in hoja.iter_rows(min_row=2, values_only=True)]
    assert codigos == [100, 101, 102, 103]  # el inactivo no sale

    resultado = snies.importar(io.BytesIO(respuesta.content))
    assert (resultado.nuevos, resultado.actualizados, resultado.inactivos) == (0, 4, 0)
    despues = Programa.objects.order_by("snies").values("snies", "nombre", "nivel", "municipio")
    assert list(despues) == antes


@pytest.mark.parametrize("actor", ["dueno", "revisor", "administrador"])
def test_los_demas_roles_no_descargan_el_catalogo(client, usuarios, actor):
    client.force_login(usuarios[actor])
    assert client.get(reverse("gestor:descargar_catalogo")).status_code == 403


def test_sin_programas_no_sale_el_boton_de_descarga(sesion):
    pagina = sesion.get(reverse("gestor:catalogo")).content.decode()
    assert reverse("gestor:descargar_catalogo") not in pagina
