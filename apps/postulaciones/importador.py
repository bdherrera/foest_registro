"""Lectura de las bases históricas de FOEST (Excel 2018-2026).

Las bases cambian de columnas entre periodos. Este módulo no conoce cada formato: busca la fila
de encabezados por los nombres de columna conocidos y traduce cada fila a un ``RegistroHistorico``
con valores ya limpios. Guardar en la base de datos es tarea del comando
``importar_bases_historicas``.

Nunca lee hojas del SISBÉN ni guarda datos que no estén en ``RegistroHistorico``.
"""

from __future__ import annotations

import datetime
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

from apps.convocatorias.models import TipoBeneficio, Tramite

from .models import EstadoPostulacion

# --- Normalización ---------------------------------------------------------------------------


def normalizar(texto: object) -> str:
    """'  Número de  Documento ' -> 'NUMERO DE DOCUMENTO'."""
    if texto is None:
        return ""
    texto = unicodedata.normalize("NFKD", str(texto))
    texto = "".join(c for c in texto if not unicodedata.combining(c)).upper()
    texto = re.sub(r"[^A-Z0-9%#/ ]+", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


# Cada campo se busca por estos encabezados, en orden de preferencia. "^" = empieza por.
ALIAS: dict[str, list[str]] = {
    "numero": [
        "NUMERO DE DOCUMENTO",
        "NUMERO DE IDENTIFICACION",
        "N IDENTIFICACION",
        "NO DE DOCUMENTO",
        "NUMERO",
    ],
    "tipo": ["TIPO DE DOCUMENTO", "TIPO ID", "ID", "TIPO"],
    "nombre": [
        "^NOMBRE COMPLETO DEL POSTU",
        "NOMBRE COMPLETO",
        "^APELLIDOS Y NOMBRES",
        "^ESTUDIO DE SOLICITUDES",
    ],
    "apellido1": ["PRIMER APELLIDO"],
    "apellido2": ["SEGUNDO APELLIDO"],
    "nombre1": ["PRIMER NOMBRE", "PRIMERO NOMBRE"],
    "nombre2": ["SEGUNDO NOMBRE"],
    "nacimiento": ["^FECHA DE NACIMIENTO"],
    "genero": ["GENERO"],
    "correo1": ["CORREO ELECTRONICO 1", "CORREO ELECTRONICO"],
    "correo2": ["CORREO ELECTRONICO 2"],
    "celular1": ["CELULAR 1", "CELULAR", "TELEFONO 1", "TELEFONO DE CONTACTO"],
    "celular2": ["CELULAR 2", "TELEFONO 2"],
    "direccion": ["DIRECCION DE RESIDENCIA", "DIRECCION"],
    "sector": ["SECTOR"],
    "tramite": ["TIPO DE POSTULACION", "SU SOLICITUD ES POR"],
    "primera_vez": ["1 VEZ"],
    "renovacion": ["RN"],
    "reintegro": ["REI"],
    "resultado_incentivo": ["RESULTADO INCENTIVO"],
    "resultado_subsidio": ["^RESULTADO SUBSIDIO"],
    "resultado_formulario": ["^ESTADO 2DA ETAPA", "2DA ETAPA DE VERIFICACION", "SOLICITUD"],
    "resultado_etapa1": ["^ESTADO 1 ERA ETAPA", "ESTADO PRIMER CORTE"],
    "incentivo": ["INCENTIVO", "BENEFICIO 1", "SUBSIDIO DE MATRICULAS"],
    "subsidio": ["SUBSIDIO Y/O APOYOS", "BENEFICIO 2", "OTROS BENEFICIOS"],
    "universidad": ["UNIVERSIDAD", "^NOMBRE COMPLETO DE LA INS"],
    "programa": ["PROGRAMA", "CARRERA UNIVERSITARIA", "CARRERA"],
    "semestre": ["SEMESTRE", "SEMESTRE AL QUE INGRESA"],
    "promedio": ["PROMEDIO", "PROMEDIO DEL SEMESTRE", "PROMEDIO 1"],
    "materias": ["^N MATERIAS", "MATERIAS INSCRITAS"],
    "valor_matricula": ["VALOR MATRICULA", "VALOR DE LA MATRICULA", "VALOR DEL SEMESTRE"],
    "porcentaje": ["% BENEFICIO FOEST", "PORCENTAJE A APLICAR", "PORCENTAJE A LIQUIDAR"],
    "valor_aprobado": ["VALOR APROBADO", "VALOR APOBARDO", "VALOR BENEFICIO", "MONTO APROBADO"],
    "valor_subsidio": ["VALOR SUBSIDIO", "TOTAL SEMESTRE"],
    "radicado": ["^NO RADICADO"],
    "fecha_radicado": ["^FECHA DE STICKER", "FECHA DE RADICACION"],
    "carpeta": ["NO CARPETA", "N CARPETA"],
    "normatividad": ["^NORMATIVIDAD"],
}
# Campos para reconocer la fila de encabezados.
CLAVE_ENCABEZADO = {"numero", "tipo", "nombre", "apellido1", "correo1", "programa", "semestre"}


def _coincide(encabezado: str, alias: str) -> bool:
    if alias.startswith("^"):
        return encabezado.startswith(alias[1:])
    return encabezado == alias


def mapear_columnas(encabezados: list[object]) -> dict[str, int]:
    """Índice de columna de cada campo. Gana el primer alias que aparezca; en empate, la
    primera columna (la segunda suele ser del acudiente)."""
    normalizados = [normalizar(e) for e in encabezados]
    columnas: dict[str, int] = {}
    for campo, alias in ALIAS.items():
        for opcion in alias:
            indices = [i for i, e in enumerate(normalizados) if e and _coincide(e, opcion)]
            if indices:
                columnas[campo] = indices[0]
                break
    # Formatos 2018 y 2020-2: el resultado está en la última columna "ESTADO". En los demás,
    # "ESTADO" es el del SISBÉN y no se usa.
    if not ({"resultado_incentivo", "resultado_subsidio"} & columnas.keys()):
        estados = [i for i, e in enumerate(normalizados) if e == "ESTADO"]
        if estados:
            columnas["resultado_estado"] = estados[-1]
    return columnas


def puntaje_encabezado(fila: list[object]) -> int:
    return len(CLAVE_ENCABEZADO & mapear_columnas(fila).keys())


# --- Limpieza de valores ---------------------------------------------------------------------

TIPOS_DOCUMENTO = {"CC": "CC", "TI": "TI", "CE": "CE", "PPT": "PPT", "PEP": "PPT"}
CORREO_VALIDO = re.compile(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$")
ROMANOS = {
    "I": 1,
    "II": 2,
    "III": 3,
    "IV": 4,
    "V": 5,
    "VI": 6,
    "VII": 7,
    "VIII": 8,
    "IX": 9,
    "X": 10,
}


def texto(valor: object) -> str:
    if valor is None:
        return ""
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    return re.sub(r"\s+", " ", str(valor)).strip()


def documento(valor: object) -> str:
    limpio = re.sub(r"[^0-9A-Za-z]", "", texto(valor)).upper()
    return limpio if 5 <= len(limpio) <= 20 else ""


def tipo_documento(valor: object) -> str:
    return TIPOS_DOCUMENTO.get(re.sub(r"[^A-Z]", "", normalizar(valor)), "CC")


def correo(valor: object) -> str:
    limpio = texto(valor).lower().replace(" ", "")
    return limpio if CORREO_VALIDO.match(limpio) and len(limpio) <= 254 else ""


def celular(valor: object) -> str:
    """Primer número de 7 a 10 dígitos ('3105663280-3155756153' -> '3105663280')."""
    numeros = re.findall(r"\d{7,10}", texto(valor).replace(" ", ""))
    return numeros[0] if numeros else ""


def fecha(valor: object) -> datetime.date | None:
    if isinstance(valor, datetime.datetime):
        return valor.date()
    if isinstance(valor, datetime.date):
        return valor
    if isinstance(valor, int | float) and 20000 < valor < 60000:  # número de serie de Excel
        return datetime.date(1899, 12, 30) + datetime.timedelta(days=int(valor))
    partes = re.findall(r"\d+", texto(valor))
    if len(partes) != 3:
        return None
    a, b, c = (int(p) for p in partes)
    try:
        if a > 31:  # aaaa-mm-dd
            return datetime.date(a, b, c)
        if c < 100:
            c += 2000 if c < 50 else 1900
        if b > 12:  # mm/dd/aaaa (día y mes invertidos)
            return datetime.date(c, a, b)
        return datetime.date(c, b, a)  # dd/mm/aaaa
    except ValueError:
        return None


MAXIMO_VALOR = Decimal("9999999999")  # cabe en los campos de dinero


def decimal(valor: object) -> Decimal | None:
    numero = _decimal(valor)
    if numero is None or numero.is_nan() or abs(numero) > MAXIMO_VALOR:
        return None
    return numero.quantize(Decimal("0.01"))


def _decimal(valor: object) -> Decimal | None:
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, int | float):
        return Decimal(str(valor))
    limpio = texto(valor).replace("$", "").replace(" ", "")
    if not limpio:
        return None
    if "," in limpio and "." in limpio:  # 1.234.567,89
        limpio = limpio.replace(".", "").replace(",", ".")
    elif "," in limpio:
        limpio = limpio.replace(",", ".")
    elif limpio.count(".") > 1:  # 1.234.567
        limpio = limpio.replace(".", "")
    try:
        return Decimal(limpio)
    except InvalidOperation:
        return None


def porcentaje(valor: object) -> Decimal | None:
    """0.25 o 25 o '25%' -> 25. 'E.A.' y textos -> None."""
    numero = decimal(str(valor).replace("%", "") if isinstance(valor, str) else valor)
    if numero is None or numero < 0:
        return None
    if numero <= 1:
        numero *= 100
    return numero.quantize(Decimal("0.01")) if numero <= 100 else None


def promedio(valor: object) -> Decimal | None:
    numero = decimal(valor)
    if numero is None or numero <= 0:
        return None
    if 5 < numero <= 100:  # escala de 0 a 100
        numero = numero / 20
    return numero.quantize(Decimal("0.01")) if numero <= 5 else None


def semestre(valor: object) -> int | None:
    limpio = normalizar(valor)
    if limpio in ROMANOS:
        return ROMANOS[limpio]
    numeros = re.findall(r"\d+", limpio)
    if numeros and 1 <= int(numeros[0]) <= 12:
        return int(numeros[0])
    return None


def tramite(fila: dict[str, object]) -> str:
    valor = normalizar(fila.get("tramite"))
    if "RENOV" in valor:
        return Tramite.RENOVACION
    if "REINT" in valor:
        return Tramite.REINTEGRO
    if valor:
        return Tramite.PRIMERA_VEZ
    if normalizar(fila.get("renovacion")):
        return Tramite.RENOVACION
    if normalizar(fila.get("reintegro")):
        return Tramite.REINTEGRO
    return Tramite.PRIMERA_VEZ


def resultado(valor: object) -> str | None:
    """Estado final de la postulación a partir del texto del resultado."""
    v = normalizar(valor)
    if not v:
        return None
    if "RENUNCI" in v:
        return EstadoPostulacion.RENUNCIA
    if "DNP" in v:
        return EstadoPostulacion.CASO_DNP
    if "JUNTA" in v:
        return EstadoPostulacion.CASO_JUNTA
    if any(x in v for x in ("NO APROB", "RECHAZ", "NO CUMPLE", "NEGAD", "NO RADIC", "NO SUBSAN")):
        return EstadoPostulacion.NO_CUMPLE
    if "EXTEMPOR" in v:
        return EstadoPostulacion.EXTEMPORANEA
    # "SEGUNDA RESOLUCIÓN": aprobado en la segunda resolución del periodo.
    if "APROBAD" in v or "APROABD" in v or "SEGUNDA RESOLUCION" in v:
        return EstadoPostulacion.CUMPLE
    if v in {"CUMPLE", "RATIFICADO"}:
        return EstadoPostulacion.CUMPLE
    return None


def beneficios_de(texto_incentivo: object, texto_subsidio: object) -> list[str]:
    tipos: list[str] = []
    incentivo = normalizar(texto_incentivo)
    if incentivo and incentivo not in {"NA", "N A", "NO", "NO APLICA"}:
        excelencia = "EXCELENCIA" in incentivo or "EXELENCIA" in incentivo
        tipos.append(TipoBeneficio.INCENTIVO if excelencia else TipoBeneficio.MATRICULA)
    for parte in re.split(r"[;,]", normalizar(texto_subsidio).replace(" Y ", ";")):
        if "TRANSPORTE" in parte:
            tipos.append(TipoBeneficio.TRANSPORTE)
        elif "SOSTENIMIENTO" in parte:
            tipos.append(TipoBeneficio.SOSTENIMIENTO)
        elif "MOVILIDAD" in parte:
            tipos.append(TipoBeneficio.MOVILIDAD)
        elif "INVESTIGACION" in parte:
            tipos.append(TipoBeneficio.INVESTIGACION)
        elif "LINEA" in parte or "MATRICULA" in parte:
            tipos.append(TipoBeneficio.MATRICULA)
    return list(dict.fromkeys(tipos))


def separar_nombre(completo: str) -> tuple[str, str]:
    """'RODRIGUEZ ASPRILLA JEIMY CAROLAIN' -> ('JEIMY CAROLAIN', 'RODRIGUEZ ASPRILLA').
    Las bases escriben primero los apellidos."""
    partes = completo.split()
    if len(partes) <= 1:
        return completo, ""
    corte = 1 if len(partes) == 2 else 2
    return " ".join(partes[corte:]), " ".join(partes[:corte])


# --- Registro ---------------------------------------------------------------------------------


@dataclass
class RegistroHistorico:
    fila: int
    tipo_documento: str
    numero_documento: str
    nombres: str
    apellidos: str
    fecha_nacimiento: datetime.date | None
    genero: str
    correo_1: str
    correo_2: str
    celular_1: str
    celular_2: str
    direccion: str
    sector: str
    tramite: str
    estado: str | None
    resultado_texto: str
    beneficios: list[str]
    resultado_por_beneficio: dict[str, str | None] = field(default_factory=dict)
    institucion: str = ""
    programa: str = ""
    semestre: int | None = None
    promedio: Decimal | None = None
    materias: int | None = None
    valor_matricula: Decimal | None = None
    porcentaje: Decimal | None = None
    valor_aprobado: Decimal | None = None
    valor_subsidio: Decimal | None = None
    numero_radicado: str = ""
    fecha_radicado: datetime.date | None = None
    numero_carpeta: str = ""
    normatividad: str = ""


def _estado_general(*estados: str | None) -> str | None:
    """Si algún beneficio quedó aprobado, la postulación cumplió."""
    validos = [e for e in estados if e]
    for preferido in (
        EstadoPostulacion.CUMPLE,
        EstadoPostulacion.CASO_JUNTA,
        EstadoPostulacion.CASO_DNP,
        EstadoPostulacion.RENUNCIA,
        EstadoPostulacion.EXTEMPORANEA,
        EstadoPostulacion.NO_CUMPLE,
    ):
        if preferido in validos:
            return preferido
    return None


def registro_desde_fila(numero_fila: int, valores: list[object], columnas: dict[str, int]):
    fila = {campo: valores[i] if i < len(valores) else None for campo, i in columnas.items()}
    numero = documento(fila.get("numero"))
    if not numero:
        return None
    if "apellido1" in fila and "nombre1" in fila:
        nombres = texto(f"{texto(fila.get('nombre1'))} {texto(fila.get('nombre2'))}")
        apellidos = texto(f"{texto(fila.get('apellido1'))} {texto(fila.get('apellido2'))}")
    else:
        nombres, apellidos = separar_nombre(texto(fila.get("nombre")).upper())
    beneficios = beneficios_de(fila.get("incentivo"), fila.get("subsidio"))
    res_incentivo = resultado(fila.get("resultado_incentivo"))
    res_subsidio = resultado(fila.get("resultado_subsidio"))
    res_general = (
        resultado(fila.get("resultado_formulario"))
        or resultado(fila.get("resultado_etapa1"))
        or resultado(fila.get("resultado_estado"))
    )
    por_beneficio = {}
    for tipo in beneficios:
        es_matricula = tipo in (TipoBeneficio.MATRICULA, TipoBeneficio.INCENTIVO)
        propio = res_incentivo if es_matricula else res_subsidio
        por_beneficio[tipo] = propio or res_general
    textos = [texto(fila.get(k)) for k in ("resultado_incentivo", "resultado_subsidio")]
    textos += [texto(fila.get("resultado_formulario")), texto(fila.get("resultado_estado"))]
    return RegistroHistorico(
        fila=numero_fila,
        tipo_documento=tipo_documento(fila.get("tipo")),
        numero_documento=numero,
        nombres=nombres[:120] or "SIN NOMBRE",
        apellidos=apellidos[:120],
        fecha_nacimiento=fecha(fila.get("nacimiento")),
        genero=texto(fila.get("genero"))[:20],
        correo_1=correo(fila.get("correo1")),
        correo_2=correo(fila.get("correo2")),
        celular_1=celular(fila.get("celular1")),
        celular_2=celular(fila.get("celular2")),
        direccion=texto(fila.get("direccion"))[:200],
        sector=texto(fila.get("sector"))[:100],
        tramite=tramite(fila),
        estado=_estado_general(res_incentivo, res_subsidio, res_general),
        resultado_texto=" | ".join(t for t in textos if t)[:300],
        beneficios=beneficios,
        resultado_por_beneficio=por_beneficio,
        institucion=texto(fila.get("universidad"))[:120],
        programa=texto(fila.get("programa"))[:120],
        semestre=semestre(fila.get("semestre")),
        promedio=promedio(fila.get("promedio")),
        materias=int(m) if (m := decimal(fila.get("materias"))) and 0 < m < 30 else None,
        valor_matricula=decimal(fila.get("valor_matricula")),
        porcentaje=porcentaje(fila.get("porcentaje")),
        valor_aprobado=decimal(fila.get("valor_aprobado")),
        valor_subsidio=decimal(fila.get("valor_subsidio")),
        numero_radicado=texto(fila.get("radicado"))[:40],
        fecha_radicado=fecha(fila.get("fecha_radicado")),
        numero_carpeta=texto(fila.get("carpeta"))[:20],
        normatividad=texto(fila.get("normatividad")),
    )


# --- Libro de Excel -----------------------------------------------------------------------------


class ArchivoIlegible(Exception):
    """El archivo no se puede abrir (por ejemplo, está cifrado con contraseña)."""


def periodo_desde_nombre(nombre: str) -> str | None:
    hallado = re.search(r"(20\d{2})\s*-\s*([12])", nombre)
    return f"{hallado.group(1)}-{hallado.group(2)}" if hallado else None


def _es_hoja_excluida(nombre: str) -> bool:
    n = normalizar(nombre)
    return "SISBEN" in n or "DESPLEGABLE" in n or "PROMEDIO" in n


def leer_libro(ruta: Path, max_filas: int = 20000):
    """Devuelve (nombre de hoja, fila de encabezado, registros) de la hoja con la base."""
    import openpyxl

    try:
        libro = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
    except Exception as error:  # noqa: BLE001 - cifrado, dañado o formato antiguo
        raise ArchivoIlegible(f"{type(error).__name__}: no se pudo abrir") from error
    mejor = None
    for hoja in libro.worksheets:
        if _es_hoja_excluida(hoja.title):
            continue
        for numero, fila in enumerate(hoja.iter_rows(max_row=12, values_only=True), start=1):
            puntaje = puntaje_encabezado(list(fila))
            if puntaje >= 3 and "BASE" in normalizar(hoja.title):
                puntaje += 2  # la hoja principal se llama "BASE DE DATOS..."
            if puntaje >= 3 and (mejor is None or puntaje > mejor[0]):
                mejor = (puntaje, hoja, numero, list(fila))
    if mejor is None:
        libro.close()
        raise ArchivoIlegible("No se encontró una hoja con la base de postulaciones")
    _, hoja, fila_encabezado, encabezados = mejor
    columnas = mapear_columnas(encabezados)
    registros = []
    vacias = 0
    filas = hoja.iter_rows(min_row=fila_encabezado + 1, values_only=True)
    for numero, valores in enumerate(filas, start=fila_encabezado + 1):
        if numero > fila_encabezado + max_filas:
            break
        registro = registro_desde_fila(numero, list(valores), columnas)
        if registro is None:
            vacias += 1
            if vacias > 200:  # fin de los datos: hojas con un millón de filas vacías
                break
            continue
        vacias = 0
        registros.append(registro)
    libro.close()
    return hoja.title, fila_encabezado, columnas, registros
