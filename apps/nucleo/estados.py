"""Motor de estados genérico.

Es la única vía para cambiar el campo ``estado`` de una postulación o de un documento. Cada
transición declara quién la puede hacer y qué debe cumplirse, y cada cambio queda en la
auditoría.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from django.db import models, transaction

from .models import RegistroAuditoria, Usuario

Condicion = Callable[[Any], str | None]
Efecto = Callable[[Any, Usuario | None], None]


class TransicionNoPermitida(Exception):
    """La transición no existe, el usuario no tiene permiso o no se cumple una condición."""


@dataclass(frozen=True)
class Transicion:
    origenes: frozenset[str]
    destino: str
    roles: frozenset[str] = frozenset()
    dueno: bool = False
    sistema: bool = False
    condiciones: tuple[Condicion, ...] = ()
    efectos: tuple[Efecto, ...] = field(default=())


def transicion(
    origenes: str | Iterable[str],
    destino: str,
    *,
    roles: Iterable[str] = (),
    dueno: bool = False,
    sistema: bool = False,
    condiciones: Iterable[Condicion] = (),
    efectos: Iterable[Efecto] = (),
) -> Transicion:
    origenes = {origenes} if isinstance(origenes, str) else set(origenes)
    return Transicion(
        frozenset(origenes),
        destino,
        frozenset(roles),
        dueno,
        sistema,
        tuple(condiciones),
        tuple(efectos),
    )


class MaquinaEstados:
    def __init__(
        self,
        nombre: str,
        transiciones: Iterable[Transicion],
        obtener_dueno: Callable[[Any], Usuario | None],
        campo: str = "estado",
        al_cambiar: Callable[[Any, str, str], None] | None = None,
        bloquear_antes: Callable[[Any], None] | None = None,
    ) -> None:
        self.nombre = nombre
        self.transiciones = tuple(transiciones)
        self.obtener_dueno = obtener_dueno
        self.campo = campo
        # Se llama dentro de la transacción, después de guardar (por ejemplo, para avisar).
        self.al_cambiar = al_cambiar
        # Bloquea filas de las que depende el objeto (por ejemplo, la postulación de un
        # documento) antes que al objeto mismo, para que todos tomen los bloqueos en el mismo
        # orden y dos cambios simultáneos no se esperen el uno al otro para siempre.
        self.bloquear_antes = bloquear_antes

    def _autorizado(self, t: Transicion, obj: Any, usuario: Usuario | None) -> bool:
        if usuario is None:
            return t.sistema
        if not usuario.is_active:
            return False
        if t.dueno:
            dueno = self.obtener_dueno(obj)
            if dueno is not None and dueno.pk == usuario.pk:
                return True
        if t.roles:
            return usuario.groups.filter(name__in=t.roles).exists()
        return False

    def _buscar(self, estado_actual: str, destino: str) -> Transicion | None:
        for t in self.transiciones:
            if estado_actual in t.origenes and t.destino == destino:
                return t
        return None

    def destinos_permitidos(self, obj: Any, usuario: Usuario | None) -> list[str]:
        """Destinos que el usuario podría elegir ahora (sin evaluar condiciones)."""
        actual = getattr(obj, self.campo)
        return [
            t.destino
            for t in self.transiciones
            if actual in t.origenes and self._autorizado(t, obj, usuario)
        ]

    def transicionar(
        self,
        obj: models.Model,
        destino: str,
        usuario: Usuario | None,
        *,
        comentario: str = "",
        ip: str | None = None,
    ) -> models.Model:
        with transaction.atomic():
            if self.bloquear_antes is not None:
                self.bloquear_antes(obj)
            obj = type(obj).objects.select_for_update().get(pk=obj.pk)
            actual = getattr(obj, self.campo)
            t = self._buscar(actual, destino)
            if t is None:
                raise TransicionNoPermitida(f"No se puede pasar de {actual} a {destino}")
            if not self._autorizado(t, obj, usuario):
                raise TransicionNoPermitida("No tiene permiso para este cambio de estado")
            for condicion in t.condiciones:
                error = condicion(obj)
                if error:
                    raise TransicionNoPermitida(error)
            setattr(obj, self.campo, destino)
            for efecto in t.efectos:
                efecto(obj, usuario)
            obj.save()
            RegistroAuditoria.objects.create(
                usuario=usuario,
                accion=f"{self.nombre}.estado",
                objeto_tipo=obj._meta.label,
                objeto_id=str(obj.pk),
                antes={self.campo: actual},
                despues={self.campo: destino, "comentario": comentario},
                ip=ip,
            )
            if self.al_cambiar is not None:
                self.al_cambiar(obj, actual, destino)
        return obj
