"""Ingreso del beneficiario con correo y código de un solo uso, y vinculación con su persona."""

from __future__ import annotations

import datetime
import hashlib
import hmac
import secrets
from dataclasses import dataclass

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import roles
from .models import CodigoAcceso, Persona, RegistroAuditoria, Usuario

VIGENCIA_CODIGO = datetime.timedelta(minutes=10)
MAX_INTENTOS = 5
MAX_CODIGOS_POR_CORREO = 3  # cada 15 minutos
VENTANA_CORREO = 15 * 60
MAX_CODIGOS_POR_IP = 20  # cada hora
VENTANA_IP = 60 * 60
VERSION_AUTORIZACION_DATOS = "2026-1"


class LimiteExcedido(Exception):
    pass


class CodigoInvalido(Exception):
    pass


class VinculacionRechazada(Exception):
    """No se puede vincular la cuenta con esa persona: debe acudir a FOEST."""


def _huella(correo: str, codigo: str) -> str:
    mensaje = f"{correo}:{codigo}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), mensaje, hashlib.sha256).hexdigest()


def _normalizar(correo: str) -> str:
    return correo.strip().lower()


def _contar(clave: str, ventana: int) -> int:
    cache.add(clave, 0, ventana)
    try:
        return cache.incr(clave)
    except ValueError:  # la clave expiró entre add e incr
        cache.set(clave, 1, ventana)
        return 1


def solicitar_codigo(correo: str, ip: str | None) -> None:
    """Envía un código al correo. No revela si el correo ya existía.

    Las cuentas del personal FOEST no ingresan por esta vía: para ellas no se envía nada.
    """
    correo = _normalizar(correo)
    if ip and _contar(f"acceso:ip:{ip}", VENTANA_IP) > MAX_CODIGOS_POR_IP:
        raise LimiteExcedido("Demasiadas solicitudes desde esta red. Intente más tarde.")
    if _contar(f"acceso:correo:{correo}", VENTANA_CORREO) > MAX_CODIGOS_POR_CORREO:
        raise LimiteExcedido("Ya pedimos varios códigos para este correo. Espere 15 minutos.")

    existente = Usuario.objects.filter(email=correo).first()
    if existente and (existente.is_staff or existente.es_personal_foest):
        return

    codigo = f"{secrets.randbelow(10**6):06d}"
    with transaction.atomic():
        CodigoAcceso.objects.filter(correo=correo, usado_en__isnull=True).update(anulado=True)
        CodigoAcceso.objects.create(
            correo=correo,
            huella=_huella(correo, codigo),
            expira_en=timezone.now() + VIGENCIA_CODIGO,
        )
    send_mail(
        subject="Su código de ingreso a FOEST",
        message=(
            f"Su código de ingreso es {codigo}. Vence en 10 minutos.\n\n"
            "Si usted no lo pidió, ignore este mensaje."
        ),
        from_email=None,
        recipient_list=[correo],
    )


def validar_codigo(correo: str, codigo: str) -> Usuario:
    """Devuelve el usuario si el código es correcto. Crea la cuenta si no existe."""
    correo = _normalizar(correo)
    codigo = codigo.strip()
    with transaction.atomic():
        vigente = (
            CodigoAcceso.objects.select_for_update()
            .filter(
                correo=correo,
                usado_en__isnull=True,
                anulado=False,
                expira_en__gt=timezone.now(),
            )
            .order_by("-creado_en")
            .first()
        )
        if vigente is None:
            raise CodigoInvalido("El código venció o no existe. Pida uno nuevo.")
        if hmac.compare_digest(vigente.huella, _huella(correo, codigo)):
            vigente.usado_en = timezone.now()
            vigente.save(update_fields=["usado_en"])
            return _usuario_beneficiario(correo)
        # El intento fallido se guarda y el error se lanza fuera del bloque atómico,
        # para que el conteo de intentos no se deshaga.
        vigente.intentos += 1
        vigente.anulado = vigente.intentos >= MAX_INTENTOS
        vigente.save(update_fields=["intentos", "anulado"])
    if vigente.anulado:
        raise CodigoInvalido("Demasiados intentos. Pida un código nuevo.")
    raise CodigoInvalido("El código no es correcto.")


def _usuario_beneficiario(correo: str) -> Usuario:
    usuario, creado = Usuario.objects.get_or_create(email=correo)
    if creado:
        usuario.set_unusable_password()
        usuario.save()
        usuario.groups.add(Group.objects.get(name=roles.BENEFICIARIO))
    if not usuario.is_active or usuario.is_staff or usuario.es_personal_foest:
        raise CodigoInvalido("Esta cuenta no puede ingresar por esta vía.")
    if not usuario.correo_verificado:
        usuario.correo_verificado = True
        usuario.save(update_fields=["correo_verificado"])
    return usuario


@dataclass
class DatosVinculacion:
    tipo_documento: str
    numero_documento: str
    fecha_nacimiento: datetime.date
    fecha_expedicion: datetime.date
    nombres: str
    apellidos: str


def vincular_persona(usuario: Usuario, datos: DatosVinculacion, ip: str | None = None) -> Persona:
    """Une la cuenta con su persona. Si la persona no existe, la crea (Primera vez).

    Una persona importada se vincula solo si sus fechas registradas coinciden y no tiene otra
    cuenta. Así nadie toma el expediente de otro conociendo solo la cédula.
    """
    numero = "".join(ch for ch in datos.numero_documento if ch.isalnum()).upper()
    rechazada: Persona | None = None
    with transaction.atomic():
        if Persona.objects.filter(usuario=usuario).exists():
            raise VinculacionRechazada("Esta cuenta ya está vinculada a una persona.")
        persona = (
            Persona.objects.select_for_update()
            .filter(tipo_documento=datos.tipo_documento, numero_documento=numero)
            .first()
        )
        if persona is None:
            persona = Persona(
                tipo_documento=datos.tipo_documento,
                numero_documento=numero,
                nombres=datos.nombres.strip(),
                apellidos=datos.apellidos.strip(),
                fecha_nacimiento=datos.fecha_nacimiento,
                fecha_expedicion=datos.fecha_expedicion,
            )
            accion = "persona.creada_por_beneficiario"
        elif persona.usuario_id is not None or not _fechas_coinciden(persona, datos):
            rechazada = persona
        else:
            if persona.fecha_expedicion is None:
                persona.fecha_expedicion = datos.fecha_expedicion
            accion = "persona.vinculada"
        if rechazada is None:
            persona.usuario = usuario
            persona.autorizacion_datos_version = VERSION_AUTORIZACION_DATOS
            persona.autorizacion_datos_fecha = timezone.now()
            persona.save()
            RegistroAuditoria.objects.create(
                usuario=usuario,
                accion=accion,
                objeto_tipo="nucleo.Persona",
                objeto_id=str(persona.pk),
                ip=ip,
            )
            return persona
    RegistroAuditoria.objects.create(
        usuario=usuario,
        accion="persona.vinculacion_rechazada",
        objeto_tipo="nucleo.Persona",
        objeto_id=str(rechazada.pk),
        ip=ip,
    )
    raise VinculacionRechazada(
        "No pudimos confirmar sus datos. Acérquese a FOEST con su documento."
    )


def _fechas_coinciden(persona: Persona, datos: DatosVinculacion) -> bool:
    """Todas las fechas registradas deben coincidir, y debe haber al menos una."""
    pares = [
        (persona.fecha_nacimiento, datos.fecha_nacimiento),
        (persona.fecha_expedicion, datos.fecha_expedicion),
    ]
    registradas = [(a, b) for a, b in pares if a is not None]
    return bool(registradas) and all(a == b for a, b in registradas)


# --- Persona ya registrada en FOEST con este correo -------------------------------------------


def persona_por_correo(correo: str) -> Persona | None:
    """Persona sin cuenta cuyo correo registrado (bases de FOEST) es este.

    El código de un solo uso ya probó que quien ingresa controla el correo. Solo se propone si
    el correo pertenece a una única persona; si hay varias, debe usar el formulario.
    """
    correo = correo.strip().lower()
    candidatas = list(
        Persona.objects.filter(usuario__isnull=True)
        .filter(Q(contactos__correo_1__iexact=correo) | Q(contactos__correo_2__iexact=correo))
        .distinct()[:2]
    )
    return candidatas[0] if len(candidatas) == 1 else None


def vincular_por_correo(usuario: Usuario, ip: str | None = None) -> Persona:
    """Vincula la cuenta con la persona registrada con su correo, tras confirmar y autorizar."""
    with transaction.atomic():
        if Persona.objects.filter(usuario=usuario).exists():
            raise VinculacionRechazada("Esta cuenta ya está vinculada a una persona.")
        persona = persona_por_correo(usuario.email)
        if persona is None:
            raise VinculacionRechazada(
                "No encontramos un registro con su correo. Complete sus datos."
            )
        persona = Persona.objects.select_for_update().get(pk=persona.pk)
        if persona.usuario_id is not None:
            raise VinculacionRechazada("Este registro ya tiene una cuenta. Acuda a FOEST.")
        persona.usuario = usuario
        persona.autorizacion_datos_version = VERSION_AUTORIZACION_DATOS
        persona.autorizacion_datos_fecha = timezone.now()
        persona.save()
        RegistroAuditoria.objects.create(
            usuario=usuario,
            accion="persona.vinculada_por_correo",
            objeto_tipo="nucleo.Persona",
            objeto_id=str(persona.pk),
            ip=ip,
        )
        return persona


def ocultar(texto: str, visibles: int = 1) -> str:
    """Muestra solo el inicio de cada palabra: 'Laura Demo' -> 'L**** D***'."""
    return " ".join(p[:visibles] + "*" * max(len(p) - visibles, 0) for p in texto.split())
