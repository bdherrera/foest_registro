"""Transiciones de la postulación y de cada documento requerido."""

from django.utils import timezone

from apps.nucleo import roles
from apps.nucleo.estados import MaquinaEstados, transicion

from .models import (
    DocumentoRequerido,
    EstadoDocumento,
    EstadoPostulacion,
    Postulacion,
)

P = EstadoPostulacion
D = EstadoDocumento

REVISION = (roles.REVISOR, roles.COORDINADOR)
DECISION = (roles.COORDINADOR,)
CASOS = (P.CASO_JUNTA, P.CASO_DNP)

# Un documento cuenta como entregado si está cargado o reutilizado y no tiene observaciones.
DOCUMENTO_ENTREGADO = (D.REUTILIZADO, D.EN_REVISION, D.CUMPLE)


def _obligatorios(postulacion: Postulacion):
    return postulacion.documentos.filter(requisito__obligatorio=True)


def convocatoria_abierta(postulacion: Postulacion) -> str | None:
    if not postulacion.convocatoria.esta_abierta():
        return "La convocatoria no está abierta"
    return None


def documentos_completos(postulacion: Postulacion) -> str | None:
    if not postulacion.documentos.exists():
        return "La postulación no tiene checklist de documentos"
    faltan = _obligatorios(postulacion).exclude(estado__in=DOCUMENTO_ENTREGADO).count()
    if faltan:
        return f"Faltan {faltan} documentos obligatorios"
    return None


def datos_completos(postulacion: Postulacion) -> str | None:
    """Antes de enviar: datos de contacto y formulario GE-F041 completo."""
    if not postulacion.persona.contactos.exists():
        return "Faltan sus datos de contacto (Mis datos)"
    from .formulario import faltantes  # evita importación circular

    falta = faltantes(postulacion)
    if falta:
        extra = f" y {len(falta) - 3} más" if len(falta) > 3 else ""
        return "Falta en el formulario: " + ", ".join(falta[:3]) + extra
    return None


def hay_documentos_observados(postulacion: Postulacion) -> str | None:
    if not postulacion.documentos.filter(estado=D.SUBSANABLE).exists():
        return "No hay documentos observados"
    return None


def sin_documentos_observados(postulacion: Postulacion) -> str | None:
    if postulacion.documentos.filter(estado=D.SUBSANABLE).exists():
        return "Aún hay documentos observados por corregir"
    return None


def radicado_registrado(postulacion: Postulacion) -> str | None:
    if not postulacion.tiene_radicado:
        return "Falta registrar el número y la fecha del radicado"
    return None


def todos_cumplen(postulacion: Postulacion) -> str | None:
    pendientes = _obligatorios(postulacion).exclude(estado__in=(D.CUMPLE, D.REUTILIZADO))
    if pendientes.exists():
        return "Hay documentos obligatorios sin aprobar"
    return None


def marcar_presentacion(postulacion: Postulacion, _usuario) -> None:
    postulacion.fecha_presentacion = timezone.now()


def _dueno_postulacion(postulacion: Postulacion):
    return postulacion.persona.usuario


def _avisar(postulacion: Postulacion, origen: str, destino: str) -> None:
    from .avisos import programar  # evita importación circular

    programar(postulacion, origen, destino)


maquina_postulacion = MaquinaEstados(
    "postulacion",
    [
        transicion(
            P.BORRADOR,
            P.PRESENTADA,
            dueno=True,
            condiciones=[convocatoria_abierta, datos_completos, documentos_completos],
            efectos=[marcar_presentacion],
        ),
        transicion(P.PRESENTADA, P.EN_REVISION, roles=REVISION),
        transicion(
            P.EN_REVISION, P.SUBSANACION, roles=REVISION, condiciones=[hay_documentos_observados]
        ),
        transicion(
            P.SUBSANACION, P.EN_REVISION, dueno=True, condiciones=[sin_documentos_observados]
        ),
        transicion(P.EN_REVISION, P.CASO_JUNTA, roles=REVISION),
        transicion(P.EN_REVISION, P.CASO_DNP, roles=REVISION),
        transicion(
            P.EN_REVISION,
            P.CUMPLE,
            roles=REVISION,
            condiciones=[radicado_registrado, todos_cumplen],
        ),
        transicion(
            CASOS, P.CUMPLE, roles=DECISION, condiciones=[radicado_registrado, todos_cumplen]
        ),
        transicion(P.EN_REVISION, P.NO_CUMPLE, roles=REVISION),
        transicion(CASOS, P.NO_CUMPLE, roles=DECISION),
        # Vence el plazo de subsanación: lo hace una tarea programada o el coordinador.
        transicion(P.SUBSANACION, P.NO_CUMPLE, roles=DECISION, sistema=True),
        transicion(
            (P.BORRADOR, P.PRESENTADA, P.EN_REVISION, P.SUBSANACION),
            P.RENUNCIA,
            roles=DECISION,
            dueno=True,
        ),
        transicion((P.BORRADOR, P.PRESENTADA), P.EXTEMPORANEA, roles=DECISION),
    ],
    obtener_dueno=_dueno_postulacion,
    al_cambiar=_avisar,
)


def _postulacion_en(*estados: str):
    def condicion(documento: DocumentoRequerido) -> str | None:
        if documento.postulacion.estado not in estados:
            return "La postulación no admite este cambio en su estado actual"
        return None

    return condicion


def tiene_archivo(documento: DocumentoRequerido) -> str | None:
    if documento.archivo_id is None:
        return "El documento no tiene archivo"
    return None


def quitar_archivo(documento: DocumentoRequerido, _usuario) -> None:
    documento.archivo = None


def limpiar_observacion(documento: DocumentoRequerido, _usuario) -> None:
    documento.observacion = ""
    documento.fecha_limite_correccion = None


def bloquear_postulacion(documento: DocumentoRequerido) -> None:
    """Orden de bloqueo de todo el sistema: persona, luego postulación, luego documento.

    Así, revisar un documento y decidir la postulación al mismo tiempo no se cruzan: el
    segundo espera y evalúa sus condiciones con lo que dejó el primero.
    """
    Postulacion.objects.select_for_update().filter(pk=documento.postulacion_id).first()


def _dueno_documento(documento: DocumentoRequerido):
    return documento.postulacion.persona.usuario


EN_REVISION_FOEST = (P.EN_REVISION, P.CASO_JUNTA, P.CASO_DNP)

maquina_documento = MaquinaEstados(
    "documento",
    [
        # El beneficiario carga un archivo mientras arma la postulación.
        transicion(
            D.PENDIENTE,
            D.EN_REVISION,
            dueno=True,
            condiciones=[_postulacion_en(P.BORRADOR), tiene_archivo],
        ),
        # La cédula cambió: el documento reutilizado vuelve a pedirse.
        transicion(
            D.REUTILIZADO,
            D.PENDIENTE,
            dueno=True,
            condiciones=[_postulacion_en(P.BORRADOR)],
            efectos=[quitar_archivo],
        ),
        # Revisión de FOEST.
        transicion(
            (D.EN_REVISION, D.REUTILIZADO),
            D.CUMPLE,
            roles=REVISION,
            condiciones=[_postulacion_en(*EN_REVISION_FOEST), tiene_archivo],
        ),
        transicion(
            (D.EN_REVISION, D.REUTILIZADO),
            D.SUBSANABLE,
            roles=REVISION,
            condiciones=[_postulacion_en(*EN_REVISION_FOEST)],
        ),
        transicion(
            (D.EN_REVISION, D.REUTILIZADO, D.SUBSANABLE),
            D.NO_CUMPLE,
            roles=REVISION,
            condiciones=[_postulacion_en(*EN_REVISION_FOEST, P.SUBSANACION)],
        ),
        # El beneficiario corrige un documento observado.
        transicion(
            D.SUBSANABLE,
            D.EN_REVISION,
            dueno=True,
            condiciones=[_postulacion_en(P.SUBSANACION), tiene_archivo],
            efectos=[limpiar_observacion],
        ),
    ],
    obtener_dueno=_dueno_documento,
    bloquear_antes=bloquear_postulacion,
)
