"""Cálculo del valor de cada beneficio según la regla de su régimen.

El resultado se guarda en ``valor_calculado`` con un detalle legible de cómo se obtuvo. El valor
autorizado en la resolución y el pagado se registran aparte; el cálculo no los cambia.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from apps.catalogos.models import ParametroAnual
from apps.convocatorias.models import ModoCalculo, ReglaCalculo

from .models import BeneficioSolicitado

CIEN = Decimal(100)


class CalculoImposible(Exception):
    """Falta un dato o una regla para calcular. El mensaje es para el gestor."""


def _pesos(valor: Decimal) -> Decimal:
    return valor.quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def _formato(valor: Decimal) -> str:
    return f"${_pesos(valor):,.0f}".replace(",", ".")


def _smmlv(beneficio: BeneficioSolicitado) -> Decimal:
    anio = int(beneficio.postulacion.convocatoria.periodo[:4])
    parametro = ParametroAnual.objects.filter(anio=anio).first()
    if parametro is None:
        raise CalculoImposible(f"Falta registrar el SMMLV de {anio}")
    return parametro.smmlv


def _regla(beneficio: BeneficioSolicitado) -> ReglaCalculo:
    if beneficio.regla_id:
        regla = beneficio.regla
        if regla.regimen_id != beneficio.postulacion.regimen_id:
            raise CalculoImposible("La regla elegida no es del régimen de la postulación")
        return regla
    reglas = ReglaCalculo.objects.filter(
        regimen=beneficio.postulacion.regimen, beneficio=beneficio.tipo
    )
    if reglas.count() != 1:
        raise CalculoImposible("Elija la línea o regla de cálculo de este beneficio")
    return reglas.get()


def _porcentaje_matricula(beneficio, regla, smmlv, pasos):
    if beneficio.valor_matricula is None:
        raise CalculoImposible("Falta el valor de la matrícula")
    matricula = beneficio.valor_matricula
    pasos.append(f"Matrícula: {_formato(matricula)}")
    if regla.matricula_maxima_smmlv is not None:
        limite = regla.matricula_maxima_smmlv * smmlv
        if matricula > limite:
            pasos.append(
                f"La matrícula supera {regla.matricula_maxima_smmlv} SMMLV ({_formato(limite)}): "
                "no aplica esta línea"
            )
            return Decimal(0)
    if regla.usa_porcentaje_ies:
        if beneficio.porcentaje_ies is None:
            raise CalculoImposible("Falta el porcentaje de descuento de la institución")
        porcentaje = beneficio.porcentaje_ies
        pasos.append(f"Descuento de la institución: {porcentaje} %")
    elif regla.porcentaje_fijo is not None:
        porcentaje = regla.porcentaje_fijo
    elif beneficio.porcentaje is not None:
        porcentaje = beneficio.porcentaje
        pasos.append(f"Porcentaje asignado: {porcentaje} %")
    else:
        raise CalculoImposible("Falta el porcentaje del beneficio")
    if regla.porcentaje_minimo is not None and porcentaje < regla.porcentaje_minimo:
        pasos.append(f"Se sube al mínimo de la línea: {regla.porcentaje_minimo} %")
        porcentaje = regla.porcentaje_minimo
    if regla.porcentaje_maximo is not None and porcentaje > regla.porcentaje_maximo:
        pasos.append(f"Se baja al máximo de la línea: {regla.porcentaje_maximo} %")
        porcentaje = regla.porcentaje_maximo
    valor = matricula * porcentaje / CIEN
    pasos.append(f"{porcentaje} % de {_formato(matricula)} = {_formato(valor)}")
    beneficio.porcentaje = porcentaje
    return valor


def _recorridos(beneficio, regla, _smmlv, pasos):
    if beneficio.destino_id is None or not beneficio.dias_semana:
        raise CalculoImposible("Faltan el destino y los días por semana")
    if not regla.semanas:
        raise CalculoImposible("La regla no tiene el número de semanas del semestre")
    valor_recorrido = beneficio.destino.valor_recorrido
    valor = Decimal(beneficio.dias_semana) * valor_recorrido * regla.semanas
    pasos.append(
        f"{beneficio.dias_semana} días × {_formato(valor_recorrido)} ({beneficio.destino.nombre}) "
        f"× {regla.semanas} semanas = {_formato(valor)}"
    )
    return valor


def _smdlv_mensual(_beneficio, regla, smmlv, pasos):
    if regla.smdlv_por_mes is None or not regla.meses:
        raise CalculoImposible("La regla no tiene SMDLV por mes o número de meses")
    smdlv = smmlv / 30
    valor = regla.smdlv_por_mes * smdlv * regla.meses
    pasos.append(
        f"{regla.smdlv_por_mes} SMDLV ({_formato(smdlv)}) × {regla.meses} meses = {_formato(valor)}"
    )
    return valor


def _smmlv_fijo(_beneficio, regla, smmlv, pasos):
    if regla.smmlv_fijo is None:
        raise CalculoImposible("La regla no tiene el valor en SMMLV")
    valor = regla.smmlv_fijo * smmlv
    pasos.append(f"{regla.smmlv_fijo} SMMLV = {_formato(valor)}")
    return valor


MODOS = {
    ModoCalculo.PORCENTAJE_MATRICULA: _porcentaje_matricula,
    ModoCalculo.RECORRIDOS: _recorridos,
    ModoCalculo.SMDLV_MENSUAL: _smdlv_mensual,
    ModoCalculo.SMMLV_FIJO: _smmlv_fijo,
}


def calcular_beneficio(beneficio: BeneficioSolicitado) -> BeneficioSolicitado:
    """Calcula y guarda el valor del beneficio. Lanza ``CalculoImposible`` si falta algo."""
    regla = _regla(beneficio)
    smmlv = _smmlv(beneficio)
    pasos: list[str] = [f"Regla: {regla}", f"SMMLV {smmlv:,.0f}".replace(",", ".")]
    valor = MODOS[regla.modo](beneficio, regla, smmlv, pasos)
    if regla.tope_smmlv is not None and valor > regla.tope_smmlv * smmlv:
        tope = regla.tope_smmlv * smmlv
        pasos.append(f"Tope de {regla.tope_smmlv} SMMLV: {_formato(tope)}")
        valor = tope
    valor = _pesos(valor)
    pasos.append(f"Valor calculado: {_formato(valor)}")
    beneficio.regla = regla
    beneficio.valor_calculado = valor
    beneficio.detalle_calculo = {"pasos": pasos}
    beneficio.save(
        update_fields=[
            "regla",
            "porcentaje",
            "valor_calculado",
            "detalle_calculo",
            "actualizado_en",
        ]
    )
    return beneficio
