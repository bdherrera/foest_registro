"""Textos que se muestran al estudiante: ayudas, mensajes y declaraciones.

Están separados del código para poder corregirlos sin tocar la lógica. Cambiar un texto aquí
lo cambia en el portal y, cuando aplica, en el PDF del formulario.
"""

from __future__ import annotations

from .opciones import GrupoSisben

MENSAJE_MAXIMO = (
    "Puede pedir máximo dos beneficios: un incentivo o línea y un subsidio, o dos subsidios."
)
MENSAJE_SISBEN_INVALIDO = (
    "Escriba el grupo como aparece en su consulta del SISBÉN: una letra y un número, por "
    "ejemplo B4 o C11."
)
MENSAJE_PROMEDIO_INVALIDO = (
    "Escriba el promedio de 0 a 5, con máximo dos decimales. Por ejemplo: 4,2 o 4,25."
)
MENSAJE_NINGUNO_CON_OTRO = "Si marca Ninguno, no marque otra opción."
MENSAJE_GRUPO_UNICO = "Si marca Ninguno o Prefiero no responder, no marque otra opción."

# Explicación corta de cada opción (Acuerdo 023 de 2025). Se pinta en el formulario; la clave es
# el valor de ``ModalidadBeneficio`` o el tipo del subsidio o apoyo.
AYUDA_BENEFICIOS = {
    "s11": (
        "Para los mejores puntajes del ICFES Saber 11 de los colegios de Tocancipá (5 de "
        "colegios oficiales y 1 de no oficiales). Hasta 6 SMMLV por semestre. Pide certificado "
        "de la Secretaría de Educación y del colegio."
    ),
    "ea": (
        "Para el mejor promedio de grado 11 de cada colegio del municipio. Cubre la matrícula "
        "hasta 6 SMMLV. Pide el certificado de mejor promedio del colegio."
    ),
    "dep": (
        "Uno al año, elegido por el Instituto Municipal de Recreación y Deporte (IMRDT). "
        "Hasta 6 SMMLV por semestre. Pide certificado y acta del IMRDT."
    ),
    "cul": (
        "Uno al año, elegido por el Consejo Municipal de Cultura. Cubre la matrícula hasta "
        "6 SMMLV. Pide certificado y acta del Consejo."
    ),
    "sup": (
        "Para estudiantes con discapacidad, hasta 6 al año. Cubre la matrícula hasta 6 SMMLV. "
        "Pide certificación médica o de Desarrollo Social."
    ),
    "linea_1": (
        "Paga el 100 % de la matrícula cuando la institución tiene convenio con el municipio "
        "para esta línea."
    ),
    "linea_2": (
        "FOEST paga el 30 % de la matrícula, hasta 6 SMMLV, en cualquier institución con "
        "registro SNIES."
    ),
    "linea_3": (
        "FOEST aporta el mismo porcentaje que descuenta la institución en convenio, hasta el 25 %."
    ),
    "linea_4": (
        "Para casos que no encajan en otra línea. Hasta el 30 % cuando la matrícula no supera "
        "6 SMMLV."
    ),
    "linea_5": (
        "Para bachilleres que estudiaron en municipios aledaños. 30 %, hasta 6 SMMLV. Pide el "
        "certificado de escolaridad."
    ),
    "linea_6": (
        "Única opción para posgrado. 15 % de la matrícula, hasta 6 SMMLV (hasta 30 % con "
        "convenios vigentes)."
    ),
    "transporte": (
        "Ayuda para el desplazamiento a clases, hasta 6 SMDLV al mes, según días de clase y "
        "destino. No aplica a posgrado. Pide el horario de clases certificado."
    ),
    "sostenimiento": (
        "Para quien estudia fuera de Cundinamarca o en el exterior. Hasta 12 SMDLV al mes. "
        "Pide presupuesto y soportes."
    ),
    "movilidad": (
        "Para pasantías, intercambios o eventos académicos: hasta 5 SMMLV nacional o 10 SMMLV "
        "internacional. Lo aprueba la Junta. Pide presupuesto y check-in."
    ),
    "investigacion": (
        "Una sola vez, hasta 10 SMMLV, para un proyecto de investigación aprobado por la "
        "Junta. Pide carta de intención y anteproyecto."
    ),
}


def _ayuda_sisben() -> str:
    grupos = ", ".join(f"{g.rango} {g.descripcion}" for g in GrupoSisben)
    return (
        f"Es el grupo del SISBÉN IV: una letra y un número ({grupos}). Consúltelo en "
        "www.sisben.gov.co, opción Consulta tu grupo, con su tipo y número de documento; ahí "
        "mismo descarga el certificado que debe cargar. Si no aparece, pida la encuesta en la "
        "oficina del SISBÉN de la Alcaldía."
    )


# Nota corta que se muestra debajo del campo; la clave es el nombre del campo.
NOTAS_CAMPOS = {
    "municipio_destino": "Cualquier municipio de Colombia. Escriba y elija de la lista.",
    "promedio_once": (
        "De 0 a 5, por ejemplo 4,2. Si su colegio califica sobre 100, divida entre 20: 84 "
        "equivale a 4,2."
    ),
    "nequi": "No lo cambie hasta recibir los giros. Debe estar a su nombre.",
    "institucion_texto": "Escriba parte del nombre y elíjala de la lista del SNIES.",
    "programa_texto": "Elija el programa de la lista. Si no aparece, comuníquese con FOEST.",
}

AUTORIZACION_DATOS_SENSIBLES = (
    "Autorizo de manera expresa el tratamiento de este dato sensible para fines estadísticos y "
    "de enfoque diferencial del FOEST (Ley 1581 de 2012, art. 6)."
)

# Ayuda que se muestra con un "?" junto a la etiqueta del campo; la clave es el nombre del campo.
AYUDA_CAMPOS = {
    "sisben_categoria": _ayuda_sisben(),
    "sisben_fecha_encuesta": (
        "Es la fecha de la última encuesta del SISBÉN. Aparece en la misma consulta de "
        "www.sisben.gov.co, junto a su grupo."
    ),
}

# Texto oficial del GE-F041 v3 (noviembre de 2025), hoja "Declaraciones y chequeo".
DECLARACIONES = [
    "Declaro, de manera libre y voluntaria, que la información registrada en el presente "
    "formulario es verídica. Autorizo a la Alcaldía Municipal de Tocancipá y al FOEST a verificar, "
    "usar y almacenar mis datos personales conforme a la Ley 1581 de 2012 y demás normas "
    "aplicables en materia de protección de datos.",
    "Autorizo a la Alcaldía Municipal de Tocancipá y al FOEST para notificarme, a través de "
    "correo electrónico, cualquier actuación administrativa relacionada con el presente proceso, "
    "así como demás comunicaciones derivadas de mi condición de beneficiario.",
    "Reconozco que cualquier error, inconsistencia, omisión o falsedad en los campos de "
    "matrícula, transporte, renovación o declaraciones puede generar la anulación inmediata de "
    "mi solicitud. Soy consciente de que la información aquí reportada se entiende entregada "
    "bajo la gravedad de juramento. En caso de comprobarse adulteración o falsedad documental, "
    "acepto la suspensión inmediata de mi proceso y las demás consecuencias legales a que haya "
    "lugar.",
    "Acepto los términos y condiciones establecidos por el FOEST para el acceso, permanencia y "
    "continuidad de los beneficios otorgados, así como las obligaciones contempladas en el "
    "Acuerdo 023 de 2025, sus modificaciones y su decreto reglamentario.",
    "En caso de incumplir dichas obligaciones, autorizo a la Alcaldía Municipal de Tocancipá a "
    "reportar mi información personal a las centrales de riesgo, de conformidad con la "
    "normatividad vigente.",
    "Me comprometo, en caso de renuncia al beneficio, a informar formalmente al FOEST dentro de "
    "los quince (15) días hábiles siguientes a la radicación de la presente documentación.",
]
