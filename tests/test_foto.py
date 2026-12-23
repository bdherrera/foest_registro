"""Foto 3x4: se guarda como imagen recortada, sale en el GE-F041 y sin ella no hay descarga."""

import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image
from pypdf import PdfReader

from apps.convocatorias.models import Requisito, TipoDocumento
from apps.postulaciones import cargue_seguro as cs
from apps.postulaciones.models import Archivo, DocumentoRequerido

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


def _imagen(tamano=(600, 800), formato="JPEG", orientacion=None) -> bytes:
    """Mitad izquierda roja y mitad derecha azul, para reconocer el recorte y el giro."""
    imagen = Image.new("RGB", tamano, "red")
    imagen.paste("blue", (tamano[0] // 2, 0, *tamano))
    exif = Image.Exif()
    if orientacion:
        exif[0x0112] = orientacion
        exif[0x010F] = "Celular Ficticio"
    salida = io.BytesIO()
    imagen.save(salida, formato, exif=exif)
    return salida.getvalue()


def _abrir(contenido: bytes) -> Image.Image:
    return Image.open(io.BytesIO(contenido))


# --- Preparación de la imagen -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("tamano", "esperado"),
    [
        ((900, 1200), (900, 1200)),
        ((4000, 3000), (900, 1200)),  # horizontal de celular
        ((1080, 1920), (900, 1200)),  # vertical alargada
        ((225, 225), (169, 225)),  # pequeña: se recorta, pero no se agranda
    ],
)
def test_la_foto_queda_en_3x4(tamano, esperado):
    contenido, nombre = cs.preparar_foto([("yo.png", _imagen(tamano, "PNG"))])
    foto = _abrir(contenido)
    assert foto.format == "JPEG"
    assert foto.size == esperado
    assert nombre == "yo.jpg"


def test_la_foto_se_endereza_y_pierde_los_metadatos():
    contenido, _ = cs.preparar_foto([("yo.jpg", _imagen((800, 600), orientacion=6))])
    foto = _abrir(contenido)
    assert foto.size == (600, 800)
    assert not foto.getexif()
    # Girada 90°: lo que estaba a la izquierda queda arriba.
    assert foto.getpixel((300, 100))[0] > 200
    assert foto.getpixel((300, 700))[2] > 200


@pytest.mark.parametrize(
    ("archivos", "mensaje"),
    [
        ([], "Tome o elija"),
        ([("a.pdf", PDF)], "no un PDF"),
        ([("a.jpg", b"texto")], "JPG o PNG"),
        ([("a.jpg", _imagen()), ("b.jpg", _imagen())], "una sola foto"),
        ([("a.jpg", b"\xff\xd8\xff" + b"0" * 50)], "dañada"),
    ],
)
def test_rechaza_lo_que_no_sirve_de_foto(archivos, mensaje):
    with pytest.raises(cs.ArchivoRechazado, match=mensaje):
        cs.preparar_foto(archivos)


# --- Portal -----------------------------------------------------------------------------------


@pytest.fixture
def documento_foto(postulacion):
    tipo = TipoDocumento.objects.create(codigo="foto", nombre="Foto 3x4")
    requisito = Requisito.objects.create(
        regimen=postulacion.regimen, tramite=postulacion.tramite, tipo_documento=tipo
    )
    return DocumentoRequerido.objects.create(postulacion=postulacion, requisito=requisito)


@pytest.fixture
def portal(client, beneficiario):
    client.force_login(beneficiario)
    return client


def _cargar(portal, documento, nombre="foto-3x4.jpg", contenido=None, **extra):
    return portal.post(
        reverse("portal:cargar", args=[documento.pk]),
        {"archivo": SimpleUploadedFile(nombre, contenido or _imagen())},
        **extra,
    )


def _pagina(portal, postulacion) -> str:
    url = reverse("portal:postulacion", args=[postulacion.pk])
    return portal.get(url + "?paso=documentos").content.decode()


@pytest.mark.django_db
def test_sin_foto_no_se_descarga_el_formulario(portal, postulacion, documento_foto):
    url = reverse("portal:formulario", args=[postulacion.pk])
    assert url not in _pagina(portal, postulacion)
    # Tampoco escribiendo la dirección a mano.
    respuesta = portal.get(url)
    assert respuesta.status_code == 302
    assert respuesta.url.endswith("?paso=documentos")
    assert any("foto 3x4" in str(m) for m in respuesta.wsgi_request._messages)


@pytest.mark.django_db
def test_con_foto_se_descarga_y_sale_impresa(portal, postulacion, documento_foto):
    _cargar(portal, documento_foto)
    documento_foto.refresh_from_db()
    archivo = documento_foto.archivo
    assert archivo.tipo_mime == "image/jpeg"
    assert archivo.archivo.name.endswith(".jpg")

    url = reverse("portal:formulario", args=[postulacion.pk])
    assert url in _pagina(portal, postulacion)
    respuesta = portal.get(url)
    assert respuesta.status_code == 200
    pagina = PdfReader(io.BytesIO(respuesta.content)).pages[0]
    assert [i.image.size for i in pagina.images] == [(600, 800)]
    assert "PEGUE SU FOTO" not in pagina.extract_text()


@pytest.mark.django_db
def test_al_cargar_la_foto_se_habilita_la_descarga_sin_recargar(
    portal, postulacion, documento_foto
):
    datos = _cargar(portal, documento_foto, headers={"accept": "application/json"}).json()
    assert datos["ok"]
    url = reverse("portal:formulario", args=[postulacion.pk])
    assert url in datos["partes"]["descargar-formulario"]


@pytest.mark.django_db
def test_un_pdf_no_sirve_de_foto(portal, documento_foto):
    datos = _cargar(
        portal, documento_foto, "foto.pdf", PDF, headers={"accept": "application/json"}
    ).json()
    assert not datos["ok"]
    assert "no un PDF" in datos["mensaje"]
    assert not Archivo.objects.exists()


@pytest.mark.django_db
def test_una_foto_vieja_en_pdf_hay_que_volver_a_tomarla(
    portal, persona, postulacion, documento_foto
):
    documento_foto.archivo = Archivo.objects.create(
        persona=persona,
        tipo_documento=documento_foto.requisito.tipo_documento,
        nombre_original="descarga.jpg",
        tipo_mime="application/pdf",
        tamano=1,
        sha256="0" * 64,
    )
    documento_foto.save()
    assert "se guardó como PDF" in _pagina(portal, postulacion)
    assert portal.get(reverse("portal:formulario", args=[postulacion.pk])).status_code == 302


@pytest.mark.django_db
def test_si_la_checklist_no_pide_foto_no_se_bloquea(portal, postulacion):
    respuesta = portal.get(reverse("portal:formulario", args=[postulacion.pk]))
    assert respuesta.status_code == 200
    assert "PEGUE SU FOTO" in PdfReader(io.BytesIO(respuesta.content)).pages[0].extract_text()


@pytest.mark.django_db
def test_solo_la_foto_ofrece_la_camara(portal, postulacion, documento_foto, requisitos):
    DocumentoRequerido.objects.create(postulacion=postulacion, requisito=requisitos[0])
    assert _pagina(portal, postulacion).count("data-tomar-foto") == 1
