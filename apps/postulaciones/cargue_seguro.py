"""Cargue seguro de soportes: tipo real, fotos a PDF, PDF peligrosos y antivirus.

Todo soporte se guarda como PDF, salvo la foto 3x4, que queda en JPG para imprimirla en el
GE-F041. Las fotos del celular (una o varias, por ejemplo cédula por ambas caras) se unen en un
solo PDF. Todas quedan enderezadas y sin metadatos (los EXIF pueden traer la ubicación GPS de la
casa del estudiante).
"""

from __future__ import annotations

import io
import logging
import socket
import struct

from django.conf import settings
from PIL import Image, ImageOps, UnidentifiedImageError

logger = logging.getLogger(__name__)

PDF = "application/pdf"
JPG = "image/jpeg"
FIRMAS = {
    b"%PDF-": PDF,
    b"\xff\xd8\xff": JPG,
    b"\x89PNG\r\n\x1a\n": "image/png",
}
MAXIMO_FOTOS = 10
FOTO_3X4 = (900, 1200)  # píxeles: 3 × 4 cm a 760 ppp, unos 200 KB
LADO_MAXIMO = 2200  # píxeles: legible al imprimir en carta, sin archivos enormes
# Partes de un PDF que pueden ejecutar acciones o esconder otros archivos.
PDF_PELIGROSO = (b"/JavaScript", b"/JS ", b"/JS(", b"/Launch", b"/EmbeddedFile", b"/RichMedia")
Image.MAX_IMAGE_PIXELS = 60_000_000  # evita "bombas" de descompresión


class ArchivoRechazado(Exception):
    """El archivo no se acepta; el mensaje es para el estudiante."""


class AntivirusNoDisponible(Exception):
    """El antivirus está configurado pero no responde: no se acepta nada sin revisar."""


def tipo_real(contenido: bytes) -> str | None:
    """Tipo según los primeros bytes del archivo, no según su nombre."""
    for firma, mime in FIRMAS.items():
        if contenido.startswith(firma):
            return mime
    return None


def revisar_pdf(contenido: bytes) -> None:
    if b"/Encrypt" in contenido:
        raise ArchivoRechazado("El PDF tiene contraseña. Cárguelo sin contraseña")
    if any(marca in contenido for marca in PDF_PELIGROSO):
        raise ArchivoRechazado(
            "El PDF trae contenido activo (scripts o adjuntos). Imprímalo a PDF de nuevo o "
            "cargue una foto del documento"
        )


def _abrir_limpia(contenido: bytes) -> Image.Image:
    """La foto enderezada y sin metadatos (se copian solo los píxeles), de lado máximo limitado."""
    try:
        with Image.open(io.BytesIO(contenido)) as imagen:
            imagen = ImageOps.exif_transpose(imagen)
            imagen.thumbnail((LADO_MAXIMO, LADO_MAXIMO))
            limpia = Image.new("RGB", imagen.size, "white")
            limpia.paste(imagen.convert("RGBA"), mask=imagen.convert("RGBA").split()[-1])
            return limpia
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise ArchivoRechazado("Una de las fotos está dañada o no es una imagen") from error


def fotos_a_pdf(fotos: list[bytes]) -> bytes:
    """Une una o varias fotos en un PDF, una por página, enderezadas y sin metadatos."""
    paginas = [_abrir_limpia(contenido) for contenido in fotos]
    salida = io.BytesIO()
    paginas[0].save(
        salida, "PDF", save_all=True, append_images=paginas[1:], resolution=200.0, quality=85
    )
    return salida.getvalue()


def preparar(archivos: list[tuple[str, bytes]]) -> tuple[bytes, str]:
    """Valida lo cargado y devuelve (PDF final, nombre sugerido).

    Acepta un PDF, o una o varias fotos JPG/PNG que se convierten en un PDF.
    """
    if not archivos:
        raise ArchivoRechazado("Elija un archivo para cargar")
    tipos = [tipo_real(contenido[:16]) for _, contenido in archivos]
    if None in tipos:
        raise ArchivoRechazado("Solo se aceptan archivos PDF, JPG o PNG")
    nombre = archivos[0][0].rsplit(".", 1)[0][:200] or "soporte"
    if PDF in tipos:
        if len(archivos) > 1:
            raise ArchivoRechazado("Cargue un solo PDF, o varias fotos, pero no ambos")
        contenido = archivos[0][1]
        revisar_pdf(contenido)
        return contenido, f"{nombre}.pdf"
    if len(archivos) > MAXIMO_FOTOS:
        raise ArchivoRechazado(f"Cargue máximo {MAXIMO_FOTOS} fotos por documento")
    return fotos_a_pdf([contenido for _, contenido in archivos]), f"{nombre}.pdf"


def preparar_foto(archivos: list[tuple[str, bytes]]) -> tuple[bytes, str]:
    """Foto 3x4: una sola imagen, recortada a esa proporción y guardada como JPG.

    El recorte es centrado a lo ancho y deja más arriba que abajo, donde suele estar la cara. La
    que se toma con la cámara ya llega en 3x4, así que no pierde nada.
    """
    if not archivos:
        raise ArchivoRechazado("Tome o elija una foto")
    if len(archivos) > 1:
        raise ArchivoRechazado("Cargue una sola foto")
    nombre, contenido = archivos[0]
    if tipo_real(contenido[:16]) in (None, PDF):
        raise ArchivoRechazado("La foto debe ser una imagen JPG o PNG, no un PDF")
    foto = _abrir_limpia(contenido)
    ancho, alto = FOTO_3X4
    escala = min(1, foto.width / ancho, foto.height / alto)  # una foto pequeña no se agranda
    tamano = (max(3, round(ancho * escala)), max(4, round(alto * escala)))
    foto = ImageOps.fit(foto, tamano, Image.Resampling.LANCZOS, centering=(0.5, 0.35))
    salida = io.BytesIO()
    foto.save(salida, "JPEG", quality=88)
    return salida.getvalue(), f"{nombre.rsplit('.', 1)[0][:200] or 'foto'}.jpg"


# --- Antivirus (ClamAV) ----------------------------------------------------------------------


def antivirus_configurado() -> bool:
    return bool(getattr(settings, "CLAMAV_HOST", ""))


def escanear(contenido: bytes) -> None:
    """Revisa el contenido con ClamAV (protocolo INSTREAM de clamd).

    Sin CLAMAV_HOST no se revisa (desarrollo). Si está configurado y no responde, se rechaza
    el cargue: nunca se guarda un archivo sin revisar.
    """
    if not antivirus_configurado():
        return
    try:
        with socket.create_connection(
            (settings.CLAMAV_HOST, settings.CLAMAV_PUERTO), timeout=settings.CLAMAV_ESPERA
        ) as conexion:
            conexion.sendall(b"zINSTREAM\0")
            for inicio in range(0, len(contenido), 64 * 1024):
                bloque = contenido[inicio : inicio + 64 * 1024]
                conexion.sendall(struct.pack("!L", len(bloque)) + bloque)
            conexion.sendall(struct.pack("!L", 0))
            respuesta = b""
            while not respuesta.endswith(b"\0"):
                parte = conexion.recv(4096)
                if not parte:
                    break
                respuesta += parte
    except OSError as error:
        logger.error("Antivirus no disponible: %s", error)
        raise AntivirusNoDisponible from error
    texto = respuesta.rstrip(b"\0").decode("utf-8", "replace")
    if texto.endswith("FOUND"):
        logger.warning("Archivo infectado rechazado: %s", texto)
        raise ArchivoRechazado("El antivirus encontró un problema en el archivo. No se guardó")
    if not texto.endswith("OK"):
        logger.error("Respuesta inesperada del antivirus: %s", texto)
        raise AntivirusNoDisponible(texto)
