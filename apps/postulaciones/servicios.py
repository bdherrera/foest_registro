"""Reglas del beneficiario: trámite y régimen propuestos, checklist y reutilización de archivos."""

from __future__ import annotations

import calendar
import datetime
import hashlib
from collections.abc import Iterable
from dataclasses import dataclass

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import UploadedFile
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.convocatorias.models import Convocatoria, Regimen, Requisito, TipoDocumento, Tramite
from apps.nucleo import roles
from apps.nucleo.estados import TransicionNoPermitida
from apps.nucleo.models import Persona, RegistroAuditoria, Usuario

from . import cargue_seguro
from .estados import bloquear_postulacion, maquina_documento
from .models import (
    Archivo,
    BeneficioSolicitado,
    DocumentoRequerido,
    EstadoDocumento,
    EstadoPostulacion,
    Postulacion,
    ResultadoBeneficio,
    RevisionDocumento,
)
from .opciones import MAXIMO_BENEFICIOS
from .textos import MENSAJE_MAXIMO

TAMANO_MAXIMO = 10 * 1024 * 1024  # 10 MB: lo que se guarda (el PDF final)
# Lo que se recibe: varias fotos de celular pesan más que el PDF que resulta de unirlas. El proxy
# debe admitir un poco más que esto (despliegue/Caddyfile).
TAMANO_MAXIMO_RECIBIDO = 50 * 1024 * 1024


class ReglaIncumplida(Exception):
    """La acción no se puede hacer por una regla de negocio. El mensaje es para el usuario."""


class ArchivoCambiado(ReglaIncumplida):
    """El documento cambió de archivo entre que el revisor lo abrió y guardó su revisión."""


# --- Periodos y régimen ---------------------------------------------------------------------


def periodo_anterior(periodo: str) -> str:
    anio, semestre = periodo.split("-")
    return f"{anio}-1" if semestre == "2" else f"{int(anio) - 1}-2"


def regimen_vigente(periodo: str) -> Regimen:
    regimen = Regimen.objects.filter(vigente_desde__lte=periodo).order_by("-vigente_desde").first()
    if regimen is None:
        raise ReglaIncumplida(f"No hay un régimen vigente para {periodo}")
    return regimen


@dataclass(frozen=True)
class Propuesta:
    tramite: str
    regimen: Regimen
    motivo: str


def _ultima_con_beneficio(persona: Persona, antes_de: str) -> Postulacion | None:
    return (
        persona.postulaciones.filter(
            convocatoria__periodo__lt=antes_de,
            estado=EstadoPostulacion.CUMPLE,
            beneficios__resultado=ResultadoBeneficio.APROBADO,
        )
        .select_related("convocatoria", "regimen")
        .order_by("-convocatoria__periodo")
        .first()
    )


def proponer_tramite(persona: Persona, convocatoria: Convocatoria) -> Propuesta:
    """Propone el trámite y el régimen según el historial de beneficios de la persona."""
    periodo = convocatoria.periodo
    previa = _ultima_con_beneficio(persona, periodo)
    if previa is None:
        regimen = regimen_vigente(periodo)
        return Propuesta(
            Tramite.PRIMERA_VEZ, regimen, f"No registra beneficios anteriores a {periodo}."
        )
    ultimo = previa.convocatoria.periodo
    if ultimo == periodo_anterior(periodo):
        return Propuesta(
            Tramite.RENOVACION,
            previa.regimen,
            f"Tuvo beneficio en {ultimo}; conserva el régimen de su ingreso.",
        )
    if previa.regimen.amparado_en_reintegro:
        regimen = previa.regimen
        motivo = f"Su último beneficio fue en {ultimo}; conserva el régimen por la transición."
    else:
        regimen = regimen_vigente(periodo)
        motivo = f"Su último beneficio fue en {ultimo}; su régimen anterior ya no aplica."
    return Propuesta(Tramite.REINTEGRO, regimen, motivo)


# --- Postulación y checklist ----------------------------------------------------------------


# Si la postulación terminó así, la persona puede hacer otra en la misma convocatoria abierta.
ESTADOS_PERMITEN_NUEVA = (EstadoPostulacion.NO_CUMPLE, EstadoPostulacion.RENUNCIA)


@transaction.atomic
def crear_postulacion(
    persona: Persona, convocatoria: Convocatoria, beneficios: Iterable[str]
) -> Postulacion:
    if not convocatoria.esta_abierta():
        raise ReglaIncumplida("La convocatoria no está abierta")
    # Bloquea a la persona: si llegan dos peticiones a la vez (doble clic, dos pestañas), la
    # segunda espera aquí y encuentra la postulación que creó la primera.
    Persona.objects.select_for_update().filter(pk=persona.pk).first()
    existente = (
        Postulacion.objects.filter(persona=persona, convocatoria=convocatoria)
        .exclude(estado__in=ESTADOS_PERMITEN_NUEVA)
        .first()
    )
    if existente:
        return existente
    beneficios = list(dict.fromkeys(beneficios))
    if not beneficios:
        raise ReglaIncumplida("Elija al menos un beneficio")
    if len(beneficios) > MAXIMO_BENEFICIOS:
        raise ReglaIncumplida(MENSAJE_MAXIMO)
    propuesta = proponer_tramite(persona, convocatoria)
    postulacion = Postulacion.objects.create(
        persona=persona,
        convocatoria=convocatoria,
        tramite=propuesta.tramite,
        regimen=propuesta.regimen,
    )
    BeneficioSolicitado.objects.bulk_create(
        BeneficioSolicitado(postulacion=postulacion, tipo=tipo) for tipo in beneficios
    )
    generar_checklist(postulacion)
    return postulacion


@transaction.atomic
def cambiar_beneficios(postulacion: Postulacion, beneficios: Iterable[str]) -> None:
    exigir_borrador(postulacion)
    beneficios = set(beneficios)
    if not beneficios:
        raise ReglaIncumplida("Elija al menos un beneficio")
    if len(beneficios) > MAXIMO_BENEFICIOS:
        raise ReglaIncumplida(MENSAJE_MAXIMO)
    postulacion.beneficios.exclude(tipo__in=beneficios).delete()
    actuales = set(postulacion.beneficios.values_list("tipo", flat=True))
    BeneficioSolicitado.objects.bulk_create(
        BeneficioSolicitado(postulacion=postulacion, tipo=tipo) for tipo in beneficios - actuales
    )
    generar_checklist(postulacion)


def exigir_borrador(postulacion: Postulacion) -> None:
    """Bloquea la postulación hasta el fin de la transacción y exige que siga en borrador.

    Lee el estado en la base de datos, no en el objeto en memoria: si el estudiante envió la
    postulación desde otra pestaña, el cambio que llega después ya no se aplica.
    """
    estado = (
        Postulacion.objects.select_for_update()
        .filter(pk=postulacion.pk)
        .values_list("estado", flat=True)
        .first()
    )
    if estado != EstadoPostulacion.BORRADOR:
        raise ReglaIncumplida("La postulación ya fue enviada y no se puede modificar")


def requisitos_aplicables(postulacion: Postulacion):
    beneficios = list(postulacion.beneficios.values_list("tipo", flat=True))
    return Requisito.objects.filter(
        regimen=postulacion.regimen, tramite=postulacion.tramite
    ).filter(beneficio__in=["", *beneficios])


@transaction.atomic
def generar_checklist(postulacion: Postulacion) -> list[DocumentoRequerido]:
    """Crea o recalcula la checklist. Lo ya cargado se conserva; lo que sobra se quita.

    Los archivos nunca se borran: siguen en el expediente de la persona.
    """
    exigir_borrador(postulacion)
    return _sincronizar_checklist(postulacion)


def _sincronizar_checklist(
    postulacion: Postulacion, observacion_nuevos: str = ""
) -> list[DocumentoRequerido]:
    """Deja la checklist igual a los requisitos vigentes de la postulación.

    Con ``observacion_nuevos`` (postulación ya enviada), los documentos que faltan se crean como
    Subsanables con esa observación y un plazo, para que el estudiante los cargue al subsanar.
    """
    requisitos = list(requisitos_aplicables(postulacion).select_related("tipo_documento"))
    postulacion.documentos.exclude(requisito__in=requisitos).delete()
    existentes = set(postulacion.documentos.values_list("requisito_id", flat=True))
    referencia = timezone.localdate()
    limite = None
    if observacion_nuevos:
        limite = sumar_dias_habiles(referencia, postulacion.convocatoria.dias_subsanacion)
    nuevos = []
    for requisito in requisitos:
        if requisito.pk in existentes:
            continue
        archivo = archivo_reutilizable(
            postulacion.persona, requisito.tipo_documento, referencia, excluir=postulacion
        )
        if archivo:
            estado = EstadoDocumento.REUTILIZADO
        elif observacion_nuevos:
            estado = EstadoDocumento.SUBSANABLE
        else:
            estado = EstadoDocumento.PENDIENTE
        nuevos.append(
            DocumentoRequerido(
                postulacion=postulacion,
                requisito=requisito,
                archivo=archivo,
                estado=estado,
                observacion=observacion_nuevos if estado == EstadoDocumento.SUBSANABLE else "",
                fecha_limite_correccion=limite if estado == EstadoDocumento.SUBSANABLE else None,
            )
        )
    DocumentoRequerido.objects.bulk_create(nuevos)
    return list(postulacion.documentos.select_related("requisito__tipo_documento"))


def _sumar_meses(fecha: datetime.date, meses: int) -> datetime.date:
    mes = fecha.month - 1 + meses
    anio, mes = fecha.year + mes // 12, mes % 12 + 1
    return datetime.date(anio, mes, min(fecha.day, calendar.monthrange(anio, mes)[1]))


def archivo_reutilizable(
    persona: Persona,
    tipo: TipoDocumento,
    referencia: datetime.date,
    excluir: Postulacion | None = None,
) -> Archivo | None:
    """Último archivo aprobado de la persona que se puede volver a usar.

    Se reutilizan los permanentes y el documento de identidad. Los que tienen vigencia, solo
    si siguen vigentes en la fecha de referencia (contada desde que se cargó el archivo). Los
    documentos del periodo nunca se reutilizan.
    """
    if not (tipo.permanente or tipo.es_identidad or tipo.vigencia_meses):
        return None
    aprobados = DocumentoRequerido.objects.filter(
        postulacion__persona=persona,
        requisito__tipo_documento=tipo,
        estado=EstadoDocumento.CUMPLE,
        archivo__isnull=False,
    )
    if excluir is not None:
        aprobados = aprobados.exclude(postulacion=excluir)
    ultimo = aprobados.select_related("archivo").order_by("-archivo__creado_en").first()
    if ultimo is None:
        return None
    archivo = ultimo.archivo
    if tipo.vigencia_meses and not (tipo.permanente or tipo.es_identidad):
        vence = _sumar_meses(timezone.localdate(archivo.creado_en), tipo.vigencia_meses)
        if vence < referencia:
            return None
    return archivo


# --- Archivos -------------------------------------------------------------------------------


def es_correccion_sin_enviar(documento: DocumentoRequerido) -> bool:
    """El estudiante ya corrigió este documento, pero aún no pulsa "Enviar correcciones".

    Mientras no las envíe puede cambiar el archivo. No aplica a lo que cargó antes de enviar la
    postulación ni a un archivo que FOEST ya revisó.
    """
    postulacion = documento.postulacion
    archivo = documento.archivo
    return (
        postulacion.estado == EstadoPostulacion.SUBSANACION
        and documento.estado == EstadoDocumento.EN_REVISION
        and archivo is not None
        and postulacion.fecha_presentacion is not None
        and archivo.creado_en > postulacion.fecha_presentacion
        and not documento.revisiones.filter(archivo=archivo).exists()
    )


def foto_para_formulario(documentos: Iterable[DocumentoRequerido]) -> tuple[bool, Archivo | None]:
    """Si la checklist pide la foto 3x4, y la imagen que se imprime en el GE-F041 (si ya está).

    Una foto guardada como PDF (cargada antes de este cambio) no se puede imprimir en el
    formulario: hay que volver a tomarla o cargarla.
    """
    fotos = [d for d in documentos if d.requisito.tipo_documento.es_foto]
    lista = next((d.archivo for d in fotos if d.archivo and d.archivo.es_imagen), None)
    return bool(fotos), lista


def cargar_archivo(
    documento: DocumentoRequerido,
    subido: UploadedFile | list[UploadedFile],
    usuario: Usuario,
) -> DocumentoRequerido:
    """Guarda una versión nueva del soporte y pasa el documento a revisión.

    Acepta un PDF o una o varias fotos (que se unen en un PDF). La foto 3x4 es una sola imagen y
    se guarda como JPG. Todo pasa por el antivirus.
    La conversión y el antivirus se hacen antes de bloquear filas, porque pueden tardar.
    """
    if documento.postulacion.persona.usuario_id != usuario.pk:
        raise TransicionNoPermitida("No puede cargar documentos de otra persona")
    subidos = subido if isinstance(subido, list) else [subido]
    if sum(s.size for s in subidos) > TAMANO_MAXIMO_RECIBIDO:
        raise ReglaIncumplida(
            "Lo que eligió pesa demasiado. Cargue un PDF de hasta 10 MB, o fotos que sumen "
            "hasta 50 MB"
        )
    if documento.requisito.tipo_documento.es_foto:
        preparar, mime = cargue_seguro.preparar_foto, cargue_seguro.JPG
    else:
        preparar, mime = cargue_seguro.preparar, cargue_seguro.PDF
    try:
        contenido, nombre = preparar([(s.name, s.read()) for s in subidos])
        if len(contenido) > TAMANO_MAXIMO:
            raise ReglaIncumplida(
                "El archivo supera 10 MB. Cargue uno más liviano o menos fotos por documento"
            )
        cargue_seguro.escanear(contenido)
    except cargue_seguro.ArchivoRechazado as error:
        raise ReglaIncumplida(str(error)) from error
    except cargue_seguro.AntivirusNoDisponible as error:
        raise ReglaIncumplida(
            "No se pudo revisar el archivo con el antivirus. Intente de nuevo en unos minutos"
        ) from error
    subido = ContentFile(contenido, name=nombre)
    huella = hashlib.sha256(contenido)

    with transaction.atomic():
        return _guardar_version(documento, subido, huella, subidos[0].name, mime, usuario)


def _guardar_version(documento, subido, huella, nombre_original, mime, usuario):
    # Orden de bloqueo fijo (persona, postulación, documento) para que dos cargas a la vez no se
    # crucen: la segunda espera, ve el estado que dejó la primera y numera la versión siguiente.
    persona = Persona.objects.select_for_update().get(pk=documento.postulacion.persona_id)
    bloquear_postulacion(documento)
    documento = (
        DocumentoRequerido.objects.select_for_update(of=("self",))
        .select_related("postulacion", "requisito__tipo_documento")
        .get(pk=documento.pk)
    )
    tipo = documento.requisito.tipo_documento
    estado = documento.estado
    if estado == EstadoDocumento.EN_REVISION:
        # Reemplazo antes de enviar: la postulación en borrador, o una corrección sin enviar.
        if not es_correccion_sin_enviar(documento):
            exigir_borrador(documento.postulacion)
    elif estado not in (EstadoDocumento.PENDIENTE, EstadoDocumento.SUBSANABLE):
        raise ReglaIncumplida("Este documento no admite un archivo nuevo en su estado actual")
    version = Archivo.objects.filter(persona=persona, tipo_documento=tipo).count() + 1
    archivo = Archivo(
        persona=persona,
        tipo_documento=tipo,
        nombre_original=nombre_original[:255],
        tipo_mime=mime,
        tamano=subido.size,
        sha256=huella.hexdigest(),
        version=version,
        subido_por=usuario,
    )
    archivo.archivo.save(subido.name, subido, save=False)
    archivo.save()

    DocumentoRequerido.objects.filter(pk=documento.pk).update(archivo=archivo)
    if estado == EstadoDocumento.EN_REVISION:
        documento.refresh_from_db()
        return documento
    return maquina_documento.transicionar(documento, EstadoDocumento.EN_REVISION, usuario)


# --- Revisión del gestor ----------------------------------------------------------------------


def sumar_dias_habiles(fecha: datetime.date, dias: int) -> datetime.date:
    """Suma días de lunes a viernes. Los festivos se agregan cuando exista el calendario."""
    while dias > 0:
        fecha += datetime.timedelta(days=1)
        if fecha.weekday() < 5:
            dias -= 1
    return fecha


@transaction.atomic
def revisar_documento(
    documento: DocumentoRequerido,
    estado: str,
    revisor: Usuario,
    comentario: str = "",
    archivo_visto: str | None = None,
) -> DocumentoRequerido:
    """Registra la revisión de un documento y cambia su estado por el motor de estados.

    ``archivo_visto`` es el id del archivo que el revisor tenía en pantalla. Si el estudiante
    cargó otro mientras tanto, la revisión no se guarda: se calificaría un archivo que no vio.
    """
    if estado == EstadoDocumento.SUBSANABLE and not comentario.strip():
        raise ReglaIncumplida("Escriba qué debe corregir el estudiante")
    if archivo_visto is not None:
        bloquear_postulacion(documento)
        actual = (
            DocumentoRequerido.objects.select_for_update()
            .filter(pk=documento.pk)
            .values_list("archivo_id", flat=True)
            .first()
        )
        if archivo_visto != (str(actual) if actual else ""):
            raise ArchivoCambiado(
                "El estudiante subió otra versión mientras usted revisaba. Revise la nueva."
            )
    documento = maquina_documento.transicionar(documento, estado, revisor, comentario=comentario)
    if estado == EstadoDocumento.SUBSANABLE:
        dias = documento.postulacion.convocatoria.dias_subsanacion
        documento.observacion = comentario.strip()
        documento.fecha_limite_correccion = sumar_dias_habiles(timezone.localdate(), dias)
        documento.save(update_fields=["observacion", "fecha_limite_correccion", "actualizado_en"])
    elif estado == EstadoDocumento.NO_CUMPLE:
        documento.observacion = comentario.strip()
        documento.save(update_fields=["observacion", "actualizado_en"])
    RevisionDocumento.objects.create(
        documento=documento,
        archivo=documento.archivo,
        revisor=revisor,
        estado=estado,
        comentario=comentario.strip(),
    )
    return documento


# Mientras la postulación está en trámite, el estudiante puede registrar o corregir su radicado.
ESTADOS_ADMITEN_RADICADO = (
    EstadoPostulacion.PRESENTADA,
    EstadoPostulacion.EN_REVISION,
    EstadoPostulacion.SUBSANACION,
    EstadoPostulacion.CASO_JUNTA,
    EstadoPostulacion.CASO_DNP,
)


@transaction.atomic
def registrar_radicado(
    postulacion: Postulacion,
    numero: str,
    fecha: datetime.date,
    usuario: Usuario,
    numero_carpeta: str = "",
    ip: str | None = None,
) -> Postulacion:
    """El estudiante registra el número del sticker que le dio la Alcaldía al radicar.

    La radicación es un proceso externo; aquí solo queda el número como llave de control
    documental. Solo el dueño de la postulación lo registra, y FOEST lo consulta.
    """
    if postulacion.persona.usuario_id != usuario.pk:
        raise TransicionNoPermitida("Solo el estudiante registra el radicado de su postulación")
    postulacion = Postulacion.objects.select_for_update().get(pk=postulacion.pk)
    if postulacion.estado not in ESTADOS_ADMITEN_RADICADO:
        raise ReglaIncumplida("Primero envíe la postulación; con decisión final ya no se cambia")
    numero = numero.strip().upper()
    if not numero:
        raise ReglaIncumplida("Escriba el número de radicado")
    if fecha > timezone.localdate():
        raise ReglaIncumplida("La fecha del radicado no puede ser futura")
    if fecha < postulacion.convocatoria.fecha_apertura:
        raise ReglaIncumplida("La fecha del radicado es anterior a la apertura de la convocatoria")
    repetido = (
        Postulacion.objects.filter(
            numero_radicado__iexact=numero, convocatoria=postulacion.convocatoria
        )
        .exclude(pk=postulacion.pk)
        .exists()
    )
    if repetido:
        raise ReglaIncumplida("Ese número de radicado ya está registrado en otra postulación")
    antes = {
        "numero_radicado": postulacion.numero_radicado,
        "fecha_radicado": postulacion.fecha_radicado.isoformat()
        if postulacion.fecha_radicado
        else None,
    }
    try:
        # La restricción única de la base cubre el caso de dos estudiantes registrando el
        # mismo número al mismo tiempo (los dos pasan la consulta de arriba).
        with transaction.atomic():
            Postulacion.objects.filter(pk=postulacion.pk).update(
                numero_radicado=numero,
                fecha_radicado=fecha,
                numero_carpeta=numero_carpeta.strip(),
            )
    except IntegrityError as error:
        raise ReglaIncumplida(
            "Ese número de radicado ya está registrado en otra postulación"
        ) from error
    RegistroAuditoria.objects.create(
        usuario=usuario,
        accion="postulacion.radicado",
        objeto_tipo="postulaciones.Postulacion",
        objeto_id=str(postulacion.pk),
        antes=antes,
        despues={"numero_radicado": numero, "fecha_radicado": fecha.isoformat()},
        ip=ip,
    )
    postulacion.refresh_from_db()
    return postulacion


# Estados en los que ya no se corrige el trámite: la decisión está tomada.
ESTADOS_CERRADOS = (
    EstadoPostulacion.CUMPLE,
    EstadoPostulacion.NO_CUMPLE,
    EstadoPostulacion.RENUNCIA,
    EstadoPostulacion.EXTEMPORANEA,
)


@transaction.atomic
def corregir_tramite(
    postulacion: Postulacion,
    tramite: str,
    regimen: Regimen,
    motivo: str,
    usuario: Usuario,
    ip: str | None = None,
) -> Postulacion:
    """El gestor corrige el trámite o el régimen que propuso el sistema.

    Sirve cuando el historial está incompleto (bases antiguas sin cargar) o en casos especiales.
    Recalcula la checklist: lo que deja de aplicar se quita y lo nuevo se pide. Si la postulación
    ya fue enviada, los documentos nuevos quedan Subsanables para que el estudiante los cargue.
    """
    if not usuario.groups.filter(name__in=(roles.REVISOR, roles.COORDINADOR)).exists():
        raise TransicionNoPermitida("Solo el revisor o el coordinador corrigen el trámite")
    if not motivo.strip():
        raise ReglaIncumplida("Escriba el motivo de la corrección")
    if tramite not in Tramite.values:
        raise ReglaIncumplida("Trámite no válido")
    postulacion = Postulacion.objects.select_for_update().get(pk=postulacion.pk)
    if postulacion.estado in ESTADOS_CERRADOS:
        raise ReglaIncumplida("La postulación ya tiene una decisión final")
    if tramite == postulacion.tramite and regimen.pk == postulacion.regimen_id:
        raise ReglaIncumplida("El trámite y el régimen no cambiaron")

    antes = {
        "tramite": postulacion.tramite,
        "regimen": postulacion.regimen.codigo,
        "documentos": sorted(
            postulacion.documentos.values_list("requisito__tipo_documento__nombre", flat=True)
        ),
    }
    Postulacion.objects.filter(pk=postulacion.pk).update(tramite=tramite, regimen=regimen)
    postulacion.refresh_from_db()
    observacion = ""
    if postulacion.estado != EstadoPostulacion.BORRADOR:
        observacion = (
            f"FOEST corrigió su trámite a {Tramite(tramite).label}; cargue este documento."
        )
    documentos = _sincronizar_checklist(postulacion, observacion_nuevos=observacion)
    RegistroAuditoria.objects.create(
        usuario=usuario,
        accion="postulacion.corregir_tramite",
        objeto_tipo="postulaciones.Postulacion",
        objeto_id=str(postulacion.pk),
        antes=antes,
        despues={
            "tramite": tramite,
            "regimen": regimen.codigo,
            "documentos": sorted(str(d.requisito.tipo_documento) for d in documentos),
            "motivo": motivo.strip(),
        },
        ip=ip,
    )
    return postulacion
