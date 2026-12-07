"""Cálculo del valor de cada beneficio."""

from decimal import Decimal

import pytest
from django.urls import reverse

from apps.catalogos.models import DestinoTransporte, ParametroAnual
from apps.convocatorias.models import ModoCalculo, ReglaCalculo
from apps.postulaciones.calculos import CalculoImposible, calcular_beneficio
from apps.postulaciones.models import BeneficioSolicitado

SMMLV = Decimal("1500000")  # valor ficticio para pruebas


@pytest.fixture
def smmlv(db):
    return ParametroAnual.objects.create(anio=2026, smmlv=SMMLV)


def _beneficio(postulacion, tipo="matricula", **campos):
    return BeneficioSolicitado.objects.create(postulacion=postulacion, tipo=tipo, **campos)


def _regla(postulacion, **campos):
    campos.setdefault("beneficio", "matricula")
    return ReglaCalculo.objects.create(regimen=postulacion.regimen, **campos)


def test_linea_con_porcentaje_ies_entre_minimo_y_maximo(postulacion, smmlv):
    regla = _regla(
        postulacion,
        linea="Línea 2",
        modo=ModoCalculo.PORCENTAJE_MATRICULA,
        usa_porcentaje_ies=True,
        porcentaje_minimo=Decimal(20),
        porcentaje_maximo=Decimal(30),
    )
    beneficio = _beneficio(
        postulacion, regla=regla, valor_matricula=Decimal("4000000"), porcentaje_ies=Decimal(25)
    )
    assert calcular_beneficio(beneficio).valor_calculado == Decimal("1000000")

    beneficio.porcentaje_ies = Decimal(10)
    assert calcular_beneficio(beneficio).valor_calculado == Decimal("800000")  # sube a 20 %
    beneficio.porcentaje_ies = Decimal(50)
    beneficio = calcular_beneficio(beneficio)
    assert beneficio.valor_calculado == Decimal("1200000")  # baja a 30 %
    assert any("máximo" in paso for paso in beneficio.detalle_calculo["pasos"])


def test_porcentaje_fijo_con_tope_en_smmlv(postulacion, smmlv):
    regla = _regla(
        postulacion,
        linea="Línea 1",
        modo=ModoCalculo.PORCENTAJE_MATRICULA,
        porcentaje_fijo=Decimal(100),
        tope_smmlv=Decimal(6),
    )
    beneficio = _beneficio(postulacion, regla=regla, valor_matricula=Decimal("12000000"))
    assert calcular_beneficio(beneficio).valor_calculado == 6 * SMMLV


def test_linea_que_exige_matricula_maxima(postulacion, smmlv):
    regla = _regla(
        postulacion,
        linea="Línea 5",
        modo=ModoCalculo.PORCENTAJE_MATRICULA,
        porcentaje_fijo=Decimal(30),
        matricula_maxima_smmlv=Decimal(6),
    )
    beneficio = _beneficio(postulacion, regla=regla, valor_matricula=6 * SMMLV + 1)
    beneficio = calcular_beneficio(beneficio)
    assert beneficio.valor_calculado == 0
    assert any("no aplica" in paso for paso in beneficio.detalle_calculo["pasos"])


def test_porcentaje_asignado_por_el_gestor(postulacion, smmlv):
    regla = _regla(
        postulacion,
        linea="Línea 4",
        modo=ModoCalculo.PORCENTAJE_MATRICULA,
        porcentaje_maximo=Decimal(30),
    )
    beneficio = _beneficio(
        postulacion, regla=regla, valor_matricula=Decimal("2000000"), porcentaje=Decimal(15)
    )
    assert calcular_beneficio(beneficio).valor_calculado == Decimal("300000")


def test_transporte_por_recorridos(postulacion, smmlv):
    _regla(postulacion, beneficio="transporte", modo=ModoCalculo.RECORRIDOS, semanas=16)
    destino = DestinoTransporte.objects.create(
        nombre="Zipaquirá", valor_recorrido=Decimal("5000"), vigente_desde="2026-1"
    )
    beneficio = _beneficio(postulacion, tipo="transporte", destino=destino, dias_semana=5)
    assert calcular_beneficio(beneficio).valor_calculado == Decimal("400000")


def test_sostenimiento_en_smdlv_por_mes(postulacion, smmlv):
    _regla(
        postulacion,
        beneficio="sostenimiento",
        modo=ModoCalculo.SMDLV_MENSUAL,
        smdlv_por_mes=Decimal(12),
        meses=6,
    )
    beneficio = _beneficio(postulacion, tipo="sostenimiento")
    assert calcular_beneficio(beneficio).valor_calculado == Decimal("3600000")


def test_valor_fijo_en_smmlv(postulacion, smmlv):
    _regla(postulacion, beneficio="investigacion", modo=ModoCalculo.SMMLV_FIJO, smmlv_fijo=10)
    beneficio = _beneficio(postulacion, tipo="investigacion")
    assert calcular_beneficio(beneficio).valor_calculado == 10 * SMMLV


def test_sin_smmlv_del_anio_no_calcula(postulacion):
    _regla(postulacion, modo=ModoCalculo.PORCENTAJE_MATRICULA, porcentaje_fijo=100)
    beneficio = _beneficio(postulacion, valor_matricula=Decimal(1))
    with pytest.raises(CalculoImposible, match="SMMLV de 2026"):
        calcular_beneficio(beneficio)


def test_con_varias_lineas_hay_que_elegir(postulacion, smmlv):
    _regla(postulacion, linea="Línea 1", modo=ModoCalculo.PORCENTAJE_MATRICULA)
    _regla(postulacion, linea="Línea 2", modo=ModoCalculo.PORCENTAJE_MATRICULA)
    with pytest.raises(CalculoImposible, match="Elija la línea"):
        calcular_beneficio(_beneficio(postulacion, valor_matricula=Decimal(1)))


def test_falta_valor_de_matricula(postulacion, smmlv):
    _regla(postulacion, modo=ModoCalculo.PORCENTAJE_MATRICULA, porcentaje_fijo=100)
    with pytest.raises(CalculoImposible, match="matrícula"):
        calcular_beneficio(_beneficio(postulacion))


def test_regla_de_otro_regimen_se_rechaza(postulacion, smmlv, regimen_2023):
    otra = ReglaCalculo.objects.create(
        regimen=regimen_2023, beneficio="matricula", modo=ModoCalculo.PORCENTAJE_MATRICULA
    )
    with pytest.raises(CalculoImposible, match="régimen"):
        calcular_beneficio(_beneficio(postulacion, regla=otra, valor_matricula=Decimal(1)))


def test_calcular_desde_el_panel(client, revisor, postulacion, smmlv):
    regla = _regla(
        postulacion, linea="Línea 1", modo=ModoCalculo.PORCENTAJE_MATRICULA, porcentaje_fijo=100
    )
    beneficio = _beneficio(postulacion)
    client.force_login(revisor)
    prefijo = str(beneficio.pk)
    client.post(
        reverse("gestor:calcular", args=[beneficio.pk]),
        {f"{prefijo}-regla": str(regla.pk), f"{prefijo}-valor_matricula": "2500000"},
    )
    beneficio.refresh_from_db()
    assert beneficio.valor_calculado == Decimal("2500000")


def test_beneficiario_no_calcula(client, beneficiario, postulacion):
    beneficio = _beneficio(postulacion)
    client.force_login(beneficiario)
    assert client.post(reverse("gestor:calcular", args=[beneficio.pk])).status_code == 403
