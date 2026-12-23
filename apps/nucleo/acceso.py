"""Ingreso del beneficiario con documento, correo y código de un solo uso, y vinculación."""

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
from django.template.loader import render_to_string
from django.utils import timezone

from . import roles
from .models import CodigoAcceso, DocumentoIdentidadHistorico, Persona, RegistroAuditoria, Usuario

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


class DocumentoNoCorresponde(Exception):
    """El documento escrito no es el de la cuenta de ese correo."""


class VinculacionRechazada(Exception):
    """No se puede vincular la cuenta con esa persona: debe acudir a FOEST."""


def _huella(correo: str, codigo: str) -> str:
    mensaje = f"{correo}:{codigo}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), mensaje, hashlib.sha256).hexdigest()


def _normalizar(correo: str) -> str:
    return correo.strip().lower()


def normalizar_documento(numero: str) -> str:
    """Quita puntos, guiones y espacios: '1.000.000-002' -> '1000000002'."""
    return "".join(ch for ch in numero if ch.isalnum()).upper()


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
    minutos_vigencia = VIGENCIA_CODIGO // datetime.timedelta(minutes=1)
    send_mail(
        subject="Su código de ingreso a FOEST",
        message=(
            f"Su código de ingreso es {codigo}. Vence en {minutos_vigencia} minutos.\n\n"
            "Si usted no lo pidió, ignore este mensaje."
        ),
        from_email=None,
        recipient_list=[correo],
        html_message=render_to_string(
            "correos/codigo_acceso.html",
            {"codigo": codigo, "minutos_vigencia": minutos_vigencia},
        ),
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
    numero = normalizar_documento(datos.numero_documento)
    rechazada: Persona | None = None
    with transaction.atomic():
        if Persona.objects.filter(usuario=usuario).exists():
            raise VinculacionRechazada("Esta cuenta ya está vinculada a una persona.")
        persona = persona_por_documento(datos.tipo_documento, numero, para_actualizar=True)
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
            _actualizar_tipo_documento(persona, datos.tipo_documento)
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


# --- Documento con el que ingresa ---------------------------------------------------------------


def persona_por_documento(
    tipo: str, numero: str, *, para_actualizar: bool = False
) -> Persona | None:
    """Persona con ese número. Prefiere el mismo tipo; si no, acepta otro tipo con el mismo número
    (la T.I. pasa a C.C. con el mismo número) siempre que sea una sola persona."""
    numero = normalizar_documento(numero)
    consulta = Persona.objects.filter(numero_documento=numero)
    if para_actualizar:
        consulta = consulta.select_for_update()
    candidatas = list(consulta[:3])
    exacta = next((p for p in candidatas if p.tipo_documento == tipo), None)
    if exacta is not None:
        return exacta
    return candidatas[0] if len(candidatas) == 1 else None


def _documento_es_de(persona: Persona, numero: str) -> bool:
    """El número es el actual de la persona o uno anterior (por ejemplo su T.I.)."""
    numero = normalizar_documento(numero)
    if persona.numero_documento == numero:
        return True
    return persona.documentos_previos.filter(numero_documento=numero).exists()


def _actualizar_tipo_documento(persona: Persona, tipo: str) -> None:
    """Si ingresó con otro tipo para el mismo número (T.I. -> C.C.), guarda el anterior."""
    if persona.tipo_documento != tipo:
        DocumentoIdentidadHistorico.objects.create(
            persona=persona,
            tipo_documento=persona.tipo_documento,
            numero_documento=persona.numero_documento,
            fecha_cambio=timezone.localdate(),
        )
        persona.tipo_documento = tipo


def verificar_documento(usuario: Usuario, tipo: str, numero: str, ip: str | None = None) -> None:
    """Confirma que el documento escrito al ingresar corresponde a la cuenta de ese correo.

    Se llama después del código, cuando ya se probó que quien ingresa controla el correo.
    - Cuenta ya vinculada: el número debe ser el de su persona (actual o anterior).
    - Cuenta sin vincular: el documento no puede pertenecer a una persona con otra cuenta.
    """
    persona = Persona.objects.filter(usuario=usuario).first()
    if persona is not None:
        if _documento_es_de(persona, numero):
            return
        mensaje = (
            "Este correo está registrado con otro documento. Revise el número o acuda a FOEST."
        )
    else:
        otra = persona_por_documento(tipo, numero)
        if otra is None or otra.usuario_id is None:
            return
        persona = otra
        mensaje = (
            "Este documento ya tiene una cuenta con otro correo. Ingrese con ese correo "
            "o acuda a FOEST para cambiarlo."
        )
    RegistroAuditoria.objects.create(
        usuario=usuario,
        accion="acceso.documento_no_corresponde",
        objeto_tipo="nucleo.Persona",
        objeto_id=str(persona.pk),
        ip=ip,
    )
    raise DocumentoNoCorresponde(mensaje)


def persona_para_confirmar(tipo: str, numero: str, correo: str) -> Persona | None:
    """Persona sin cuenta con ese documento y cuyo correo registrado en FOEST es este.

    Documento y correo coinciden con las bases, y el código probó que controla el correo:
    basta con que confirme con un botón.
    """
    persona = persona_por_documento(tipo, numero)
    if persona is None or persona.usuario_id is not None:
        return None
    correo = _normalizar(correo)
    coincide = persona.contactos.filter(
        Q(correo_1__iexact=correo) | Q(correo_2__iexact=correo)
    ).exists()
    return persona if coincide else None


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


def vincular_por_correo(usuario: Usuario, tipo: str, numero: str, ip: str | None = None) -> Persona:
    """Vincula la cuenta con la persona de ese documento y correo, tras confirmar y autorizar."""
    with transaction.atomic():
        if Persona.objects.filter(usuario=usuario).exists():
            raise VinculacionRechazada("Esta cuenta ya está vinculada a una persona.")
        persona = persona_para_confirmar(tipo, numero, usuario.email)
        if persona is None:
            raise VinculacionRechazada(
                "No encontramos un registro con su documento y correo. Complete sus datos."
            )
        persona = Persona.objects.select_for_update().get(pk=persona.pk)
        if persona.usuario_id is not None:
            raise VinculacionRechazada("Este registro ya tiene una cuenta. Acuda a FOEST.")
        _actualizar_tipo_documento(persona, tipo)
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
