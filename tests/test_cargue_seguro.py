"""Cargue seguro: fotos a PDF sin metadatos, PDF peligrosos y antivirus."""

import io
import socket
import socketserver
import struct
import threading

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image

from apps.postulaciones import cargue_seguro as cs
from apps.postulaciones import servicios
from apps.postulaciones.models import Postulacion

PDF = b"%PDF-1.4 prueba"


def _foto(formato="JPEG", tamano=(60, 40), gps=False) -> bytes:
    imagen = Image.new("RGB", tamano, "red")
    salida = io.BytesIO()
    if gps:
        exif = Image.Exif()
        exif[0x010F] = "MarcaCelularFicticia"  # fabricante
        exif[0x8825] = {1: "N", 2: (4.0, 57.0, 0.0)}  # GPS
        imagen.save(salida, formato, exif=exif)
    else:
        imagen.save(salida, formato)
    return salida.getvalue()


def test_una_foto_se_convierte_en_pdf_sin_metadatos():
    pdf, nombre = cs.preparar([("cedula.jpg", _foto(gps=True))])
    assert pdf.startswith(b"%PDF-")
    assert nombre == "cedula.pdf"
    assert b"MarcaCelularFicticia" not in pdf
    assert b"Exif" not in pdf


def test_varias_fotos_quedan_en_un_solo_pdf():
    pdf, _ = cs.preparar([("frente.jpg", _foto()), ("reverso.png", _foto("PNG"))])
    assert pdf.startswith(b"%PDF-")
    assert pdf.count(b"/Type /Page") - pdf.count(b"/Type /Pages") == 2


def test_fotos_grandes_se_reducen():
    pdf, _ = cs.preparar([("grande.png", _foto("PNG", (5000, 3000)))])
    assert b"/Width 2200" in pdf


@pytest.mark.parametrize(
    ("archivos", "mensaje"),
    [
        ([("a.exe", b"MZ ejecutable")], "PDF, JPG o PNG"),
        ([("a.pdf", PDF), ("b.jpg", _foto())], "un solo PDF"),
        ([(f"{i}.jpg", _foto()) for i in range(11)], "máximo 10"),
        ([("rota.jpg", b"\xff\xd8\xff rota")], "dañada"),
        (
            [("js.pdf", b"%PDF-1.4 /OpenAction /JavaScript (x)")],
            "contenido activo",
        ),
        ([("adjunto.pdf", b"%PDF-1.7 /EmbeddedFile")], "contenido activo"),
        ([("clave.pdf", b"%PDF-1.7 /Encrypt 5 0 R")], "contraseña"),
        ([], "Elija un archivo"),
    ],
)
def test_rechazos(archivos, mensaje):
    with pytest.raises(cs.ArchivoRechazado, match=mensaje):
        cs.preparar(archivos)


def test_pdf_normal_pasa_igual():
    assert cs.preparar([("soporte.pdf", PDF)]) == (PDF, "soporte.pdf")


# --- Antivirus con un clamd falso ------------------------------------------------------------


class _ClamdFalso(socketserver.BaseRequestHandler):
    respuesta = b"stream: OK\0"

    def handle(self):
        assert self.request.recv(10) == b"zINSTREAM\0"
        recibido = b""
        while True:
            largo = struct.unpack("!L", self._leer(4))[0]
            if largo == 0:
                break
            recibido += self._leer(largo)
        self.server.recibido = recibido
        self.request.sendall(self.respuesta)

    def _leer(self, n):
        datos = b""
        while len(datos) < n:
            datos += self.request.recv(n - len(datos))
        return datos


@pytest.fixture
def clamd():
    servidor = socketserver.TCPServer(("127.0.0.1", 0), _ClamdFalso)
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    with override_settings(CLAMAV_HOST="127.0.0.1", CLAMAV_PUERTO=servidor.server_address[1]):
        yield servidor
    servidor.shutdown()
    servidor.server_close()
    _ClamdFalso.respuesta = b"stream: OK\0"


def test_antivirus_limpio(clamd):
    contenido = b"x" * 200_000  # varios bloques
    cs.escanear(contenido)
    assert clamd.recibido == contenido


def test_antivirus_detecta(clamd):
    _ClamdFalso.respuesta = b"stream: Eicar-Signature FOUND\0"
    with pytest.raises(cs.ArchivoRechazado, match="antivirus"):
        cs.escanear(b"X5O!P%@AP")


def test_antivirus_caido_no_deja_pasar_nada():
    with socket.socket() as libre:
        libre.bind(("127.0.0.1", 0))
        puerto = libre.getsockname()[1]
    with override_settings(CLAMAV_HOST="127.0.0.1", CLAMAV_PUERTO=puerto, CLAMAV_ESPERA=1):
        with pytest.raises(cs.AntivirusNoDisponible):
            cs.escanear(PDF)


def test_sin_antivirus_configurado_no_revisa():
    cs.escanear(PDF)  # desarrollo: no falla


# --- Portal ---------------------------------------------------------------------------------


@pytest.mark.django_db
def test_el_estudiante_carga_dos_fotos_y_queda_un_pdf(
    client, persona, beneficiario, convocatoria, requisitos
):
    client.force_login(beneficiario)
    client.post(reverse("portal:nueva"), {"beneficios": ["matricula"]})
    documento = Postulacion.objects.get().documentos.first()
    client.post(
        reverse("portal:cargar", args=[documento.pk]),
        {
            "archivo": [
                SimpleUploadedFile("frente.jpg", _foto()),
                SimpleUploadedFile("reverso.jpg", _foto()),
            ]
        },
    )
    documento.refresh_from_db()
    assert documento.archivo.tipo_mime == "application/pdf"
    assert documento.archivo.archivo.name.endswith(".pdf")
    assert documento.archivo.nombre_original == "frente.jpg"


@pytest.mark.django_db
def test_si_el_antivirus_falla_no_se_guarda(
    client, persona, beneficiario, convocatoria, requisitos
):
    client.force_login(beneficiario)
    client.post(reverse("portal:nueva"), {"beneficios": ["matricula"]})
    documento = Postulacion.objects.get().documentos.first()
    with socket.socket() as libre:
        libre.bind(("127.0.0.1", 0))
        puerto = libre.getsockname()[1]
    with override_settings(CLAMAV_HOST="127.0.0.1", CLAMAV_PUERTO=puerto, CLAMAV_ESPERA=1):
        respuesta = client.post(
            reverse("portal:cargar", args=[documento.pk]),
            {"archivo": SimpleUploadedFile("a.pdf", PDF)},
        )
    documento.refresh_from_db()
    assert documento.archivo is None
    assert any("antivirus" in str(m) for m in respuesta.wsgi_request._messages)


def _foto_pesada(peso: int) -> bytes:
    """Foto válida que pesa lo de una de celular (relleno después del final del JPEG)."""
    foto = _foto()
    return foto + b"0" * (peso - len(foto))


@pytest.mark.django_db
def test_varias_fotos_de_celular_se_aceptan_aunque_sumen_mas_de_10_mb(
    client, persona, beneficiario, convocatoria, requisitos
):
    client.force_login(beneficiario)
    client.post(reverse("portal:nueva"), {"beneficios": ["matricula"]})
    documento = Postulacion.objects.get().documentos.first()
    foto = _foto_pesada(5 * 1024 * 1024)
    client.post(
        reverse("portal:cargar", args=[documento.pk]),
        {"archivo": [SimpleUploadedFile(f"{i}.jpg", foto) for i in range(3)]},
    )
    documento.refresh_from_db()
    assert documento.archivo is not None
    assert documento.archivo.tamano <= servicios.TAMANO_MAXIMO


@pytest.mark.django_db
def test_rechaza_fotos_que_superan_el_total_recibido(
    monkeypatch, persona, beneficiario, convocatoria, requisitos
):
    monkeypatch.setattr(servicios, "TAMANO_MAXIMO_RECIBIDO", 1000)
    postulacion = servicios.crear_postulacion(persona, convocatoria, ["matricula"])
    fotos = [SimpleUploadedFile(f"{i}.jpg", _foto_pesada(800)) for i in range(2)]
    with pytest.raises(servicios.ReglaIncumplida, match="50 MB"):
        servicios.cargar_archivo(postulacion.documentos.first(), fotos, beneficiario)
