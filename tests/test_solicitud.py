"""Formulario de solicitud GE-F041 en línea."""

import datetime
from decimal import Decimal

import openpyxl
import pytest
from django.core.management import call_command
from django.urls import reverse

from apps.catalogos.models import DestinoTransporte, Institucion, Programa
from apps.convocatorias.models import Convocatoria, EstadoConvocatoria
from apps.nucleo.models import Persona
from apps.postulaciones import formulario, servicios
from apps.postulaciones.models import (
    DatosAcademicos,
    EstadoPostulacion,
    FormularioSolicitud,
    Postulacion,
)
from apps.postulaciones.textos import AYUDA_BENEFICIOS, MENSAJE_PROMEDIO_INVALIDO
from tests.conftest import completar_formulario, programa_ficticio

pytestmark = pytest.mark.django_db


def _datos_post(**extra):
    datos = {
        "lugar_expedicion": "Tocancipá",
        "estado_civil": "soltero",
        "eps": "Salud Total EPS",
        "afiliacion_eps": "subsidiado",
        "otros_apoyos": ["ninguno"],
        "grupos_poblacionales": ["ninguno"],
        "trabaja": "no",
        "vivienda": "propia",
        "estrato": "2",
        "personas_hogar": "3",
        "emergencia_nombre": "Madre Ficticia",
        "emergencia_telefono": "310 000 0000",
        "emergencia_parentesco": "Madre",
        "colegio": "IE Ficticia",
        "icfes_puntaje": "320",
        "icfes_anio": "2024",
        "valor_matricula": "1250000",
        "ben-modalidad": "linea_3",
        "prog-programa": str(programa_ficticio().pk),
        "prog-ciudad": "Bogotá",
        "prog-nivel": "pregrado",
        "prog-modalidad": "presencial",
        "prog-horario": "diurno",
        "prog-semestre": "1",
    }
    datos.update({f"dec-d{i}": "on" for i in range(1, 7)})
    datos.update(extra)
    return datos


@pytest.fixture
def borrador(client, beneficiario, persona, convocatoria, requisitos):
    client.force_login(beneficiario)
    client.post(reverse("portal:nueva"), {"beneficios": ["matricula"]})
    return Postulacion.objects.get(persona=persona)


def _url(postulacion, fase: str = ""):
    url = reverse("portal:solicitud", args=[postulacion.pk])
    return f"{url}?fase={fase}" if fase else url


def _guardar(client, postulacion, datos):
    """Guarda las fases del formulario en orden, como lo haría el estudiante."""
    respuesta = None
    for fase, _ in formulario.FASES:
        respuesta = client.post(_url(postulacion, fase), datos)
    return respuesta


def _todas_las_fases(client, postulacion) -> str:
    return "".join(
        client.get(_url(postulacion, fase)).content.decode()
        for fase, _ in formulario.fases_que_aplican(postulacion)
    )


def test_el_formulario_muestra_todas_las_secciones(client, borrador):
    _guardar(client, borrador, {"ben-modalidad": "linea_3", "ben-otros": ["transporte"]})
    pagina = _todas_las_fases(client, borrador)
    for texto in (
        "Datos del estudiante",
        "Contacto familiar de emergencia",
        "Beneficios que solicita",
        "Educación media",
        "Programa de educación superior",
        "Valor de la matrícula",
        "Subsidio de transporte",
        "Declaraciones",
        "Línea 2: pacto entre tres",
    ):
        assert texto in pagina


def test_guardar_completo_permite_enviar(client, borrador):
    respuesta = _guardar(client, borrador, _datos_post())
    assert respuesta.status_code == 302
    assert formulario.faltantes(borrador) == []
    f = FormularioSolicitud.objects.get(postulacion=borrador)
    assert f.emergencia_telefono == "3100000000"
    assert f.declaraciones == [True] * 6
    beneficio = borrador.beneficios.get()
    assert (beneficio.tipo, beneficio.modalidad) == ("matricula", "linea_3")
    assert beneficio.valor_matricula == 1250000


def test_se_puede_guardar_a_medias(client, borrador):
    respuesta = _guardar(client, borrador, {"eps": "Salud Total EPS", "prog-semestre": "1"})
    assert respuesta.status_code == 302
    assert FormularioSolicitud.objects.get(postulacion=borrador).eps == "Salud Total EPS"
    falta = formulario.faltantes(borrador)
    assert "Documento expedido en" in falta
    assert "Marque las 6 declaraciones" in falta


def test_sin_formulario_completo_no_se_envia(client, borrador):
    _guardar(client, borrador, _datos_post(**{"dec-d6": ""}))
    resumen = client.get(reverse("portal:resumen", args=[borrador.pk])).content.decode()
    assert "Marque las 6 declaraciones" in resumen


def test_transporte_exige_dias_destino_y_nequi(client, borrador):
    _guardar(client, borrador, _datos_post(**{"ben-otros": ["transporte"]}))
    falta = formulario.faltantes(borrador)
    assert "Días de clase" in falta
    assert "Destino (ciudad o municipio)" in falta
    assert "Celular con cuenta Nequi" in falta
    destino = DestinoTransporte.objects.create(
        nombre="Zipaquirá", valor_recorrido=4500, vigente_desde="2026-1"
    )
    _guardar(
        client,
        borrador,
        _datos_post(
            **{
                "ben-otros": ["transporte"],
                "dias_clase": ["lunes", "miercoles"],
                "municipio_destino": "Zipaquirá - Cundinamarca",
                "nequi": "3001112233",
            }
        ),
    )
    assert formulario.faltantes(borrador) == []
    transporte = borrador.beneficios.get(tipo="transporte")
    assert (transporte.destino, transporte.dias_semana) == (destino, 2)
    # La checklist incluye el documento propio del transporte.
    assert borrador.documentos.filter(requisito__beneficio="transporte").exists()


def test_grupo_poblacional_exige_autorizacion(client, borrador):
    respuesta = client.post(_url(borrador, "datos"), _datos_post(grupos_poblacionales=["victima"]))
    assert respuesta.status_code == 200  # no se guardó: falta la autorización
    assert not FormularioSolicitud.objects.get(postulacion=borrador).grupos_poblacionales
    _guardar(
        client,
        borrador,
        _datos_post(grupos_poblacionales=["victima"], autoriza_datos_sensibles="on"),
    )
    f = FormularioSolicitud.objects.get(postulacion=borrador)
    assert f.grupos_poblacionales == ["victima"]
    assert f.autoriza_datos_sensibles


def test_renovacion_pide_semestre_anterior(client, borrador):
    Postulacion.objects.filter(pk=borrador.pk).update(tramite="renovacion")
    borrador.refresh_from_db()
    _guardar(client, borrador, _datos_post())
    falta = formulario.faltantes(borrador)
    assert "Promedio" in falta
    assert "Continúa con el mismo programa e institución" in falta
    assert "Colegio" not in " ".join(falta)


def test_despues_de_enviar_no_se_cambia(client, borrador):
    _guardar(client, borrador, _datos_post())
    Postulacion.objects.filter(pk=borrador.pk).update(estado=EstadoPostulacion.PRESENTADA)
    _guardar(client, borrador, _datos_post(eps="Otra EPS"))
    assert FormularioSolicitud.objects.get(postulacion=borrador).eps == "Salud Total EPS"
    assert "disabled" in client.get(_url(borrador)).content.decode()


def test_otra_persona_no_ve_el_formulario(client, borrador, otro_beneficiario):
    Persona.objects.create(
        tipo_documento="CC",
        numero_documento="1000000009",
        nombres="Otra",
        apellidos="P",
        usuario=otro_beneficiario,
    )
    client.force_login(otro_beneficiario)
    assert client.get(_url(borrador)).status_code == 404


def test_se_precarga_con_la_postulacion_anterior(persona, convocatoria, regimen_2025):
    anterior_conv = Convocatoria.objects.create(
        periodo="2025-2",
        fecha_apertura=datetime.date(2025, 5, 1),
        fecha_cierre=datetime.date(2025, 8, 31),
        estado=EstadoConvocatoria.CERRADA,
    )
    anterior = Postulacion.objects.create(
        persona=persona, convocatoria=anterior_conv, tramite="primera_vez", regimen=regimen_2025
    )
    completar_formulario(anterior)
    nueva = Postulacion.objects.create(
        persona=persona, convocatoria=convocatoria, tramite="renovacion", regimen=regimen_2025
    )
    f = formulario.obtener(nueva)
    assert f.eps == "Salud Total EPS"
    assert f.emergencia_nombre == "Familiar Ficticio"
    assert f.declaraciones == []  # se confirman de nuevo
    assert f.valor_matricula is None  # cambia cada semestre
    academicos = DatosAcademicos.objects.get(postulacion=nueva)
    assert academicos.semestre == 3
    assert academicos.programa == programa_ficticio()
    assert academicos.programa_texto == "DERECHO"
    assert academicos.promedio is None


@pytest.mark.parametrize(
    ("valor", "texto"),
    [
        (0, "cero pesos"),
        (1000, "mil pesos"),
        (21000, "veintiún mil pesos"),
        (100000, "cien mil pesos"),
        (1000000, "un millón de pesos"),
        (1250000, "un millón doscientos cincuenta mil pesos"),
        (2500000, "dos millones quinientos mil pesos"),
        (3871519, "tres millones ochocientos setenta y un mil quinientos diecinueve pesos"),
        (None, ""),
    ],
)
def test_valor_en_letras(valor, texto):
    assert formulario.en_letras(valor) == texto


# --- Programas del SNIES ---------------------------------------------------------------------


def _libro_snies(ruta, filas):
    libro = openpyxl.Workbook()
    hoja = libro.active
    hoja.title = "Programas"
    hoja.append(
        [
            "NOMBRE_INSTITUCIÓN",
            "CÓDIGO_SNIES_DEL_PROGRAMA",
            "NOMBRE_DEL_PROGRAMA",
            "ESTADO_PROGRAMA",
            "NIVEL_ACADÉMICO",
            "NIVEL_DE_FORMACIÓN",
            "MODALIDAD",
            "DEPARTAMENTO_OFERTA_PROGRAMA",
            "MUNICIPIO_OFERTA_PROGRAMA",
        ]
    )
    for fila in filas:
        hoja.append(fila)
    libro.save(ruta)
    return ruta


FILAS_SNIES = [
    [
        "UNIVERSIDAD FICTICIA",
        101,
        "ENFERMERIA",
        "Activo",
        "Pregrado",
        "Universitario",
        "Presencial",
        "Cundinamarca",
        "Zipaquirá",
    ],
    [
        "UNIVERSIDAD FICTICIA",
        102,
        "ENFERMERIA",
        "Activo",
        "Pregrado",
        "Universitario",
        "Virtual",
        "Bogotá, D.C.",
        "Bogotá, D.C.",
    ],
    [
        "INSTITUTO FICTICIO",
        103,
        "TECNICA EN SISTEMAS",
        "Activo",
        "Pregrado",
        "Formación técnica profesional",
        "Presencial",
        "Cundinamarca",
        "Tocancipá",
    ],
    [
        "UNIVERSIDAD FICTICIA",
        104,
        "MAESTRIA EN DERECHO",
        "Activo",
        "Posgrado",
        "Maestría",
        "Presencial",
        "Bogotá, D.C.",
        "Bogotá, D.C.",
    ],
    [
        "UNIVERSIDAD FICTICIA",
        105,
        "PROGRAMA CERRADO",
        "Inactivo",
        "Pregrado",
        "Universitario",
        "Presencial",
        "Bogotá, D.C.",
        "Bogotá, D.C.",
    ],
]


def test_importar_programas_del_snies(tmp_path):
    ruta = _libro_snies(tmp_path / "Programas.xlsx", FILAS_SNIES)
    call_command("importar_programas", str(ruta))
    call_command("importar_programas", str(ruta))  # repetible
    assert Programa.objects.count() == 4
    assert Institucion.objects.count() == 2
    assert Programa.objects.get(snies="103").nivel == "tecnico"
    assert Programa.objects.get(snies="104").nivel == "posgrado"
    _libro_snies(ruta, FILAS_SNIES[:3])
    call_command("importar_programas", str(ruta))
    assert not Programa.objects.get(snies="104").activo


def test_buscar_programas(client, beneficiario, persona, tmp_path):
    call_command("importar_programas", str(_libro_snies(tmp_path / "p.xlsx", FILAS_SNIES)))
    client.force_login(beneficiario)
    url = reverse("portal:buscar_programas")
    resultados = client.get(url, {"q": "Enfermería zipaquira"}).json()["resultados"]
    assert [r["snies"] for r in resultados] == ["101"]
    assert resultados[0]["nivel"] == "pregrado"
    assert client.get(url, {"q": "en"}).json()["resultados"] == []
    assert client.get(url, {"q": "cerrado"}).json()["resultados"] == []


def test_buscar_programas_exige_sesion(client):
    respuesta = client.get(reverse("portal:buscar_programas"), {"q": "enfermeria"})
    assert respuesta.status_code == 302


def test_elegir_programa_del_catalogo_llena_snies(client, borrador, tmp_path):
    call_command("importar_programas", str(_libro_snies(tmp_path / "p.xlsx", FILAS_SNIES)))
    programa = Programa.objects.get(snies="101")
    _guardar(client, borrador, _datos_post(**{"prog-programa": str(programa.pk)}))
    academicos = DatosAcademicos.objects.get(postulacion=borrador)
    assert academicos.programa == programa
    assert academicos.snies == "101"
    assert academicos.institucion_texto == "UNIVERSIDAD FICTICIA"
    assert academicos.programa_texto == "ENFERMERIA"


def test_buscar_instituciones(client, beneficiario, persona, tmp_path):
    call_command("importar_programas", str(_libro_snies(tmp_path / "p.xlsx", FILAS_SNIES)))
    client.force_login(beneficiario)
    resultados = client.get(
        reverse("portal:buscar_instituciones"), {"q": "universidad ficti"}
    ).json()["resultados"]
    assert [r["nombre"] for r in resultados] == ["UNIVERSIDAD FICTICIA"]


def test_programas_de_una_institucion(client, beneficiario, persona, tmp_path):
    call_command("importar_programas", str(_libro_snies(tmp_path / "p.xlsx", FILAS_SNIES)))
    client.force_login(beneficiario)
    institucion = Institucion.objects.get(nombre_oficial="UNIVERSIDAD FICTICIA")
    resultados = client.get(
        reverse("portal:buscar_programas"), {"q": "", "institucion": str(institucion.pk)}
    ).json()["resultados"]
    assert resultados
    assert {r["institucion"] for r in resultados} == {"UNIVERSIDAD FICTICIA"}


def test_programa_escrito_a_mano_no_se_acepta(client, borrador):
    datos = _datos_post(**{"prog-programa": "", "prog-programa_texto": "Algo inventado"})
    respuesta = client.post(_url(borrador, "estudios"), datos)
    assert respuesta.status_code == 200
    assert "Elija el programa de la lista del SNIES." in respuesta.content.decode()
    assert not DatosAcademicos.objects.filter(postulacion=borrador).exists()


def test_destino_puede_ser_cualquier_municipio(client, borrador):
    """Sin tarifa registrada se acepta el municipio; la tarifa la asigna el gestor."""
    datos = {"ben-otros": ["transporte"], "dias_clase": ["lunes"], "nequi": "3001112233"}
    _guardar(client, borrador, _datos_post(**datos, municipio_destino="leticia"))
    f = FormularioSolicitud.objects.get(postulacion=borrador)
    assert str(f.ciudad_destino) == "Leticia - Amazonas"
    assert f.destino is None
    assert formulario.faltantes(borrador) == []
    assert borrador.beneficios.get(tipo="transporte").destino is None


def test_municipio_inexistente_o_ambiguo(client, borrador):
    for texto in ("Ciudad Inventada", "Albania"):  # Albania existe en 3 departamentos
        _guardar(client, borrador, _datos_post(**{"ben-otros": ["transporte"]}))
        respuesta = client.post(_url(borrador, "valores"), {"municipio_destino": texto})
        assert "Elija el municipio de la lista" in respuesta.content.decode()


def test_bogota_toma_la_tarifa_de_bogota(client, borrador):
    tarifa = DestinoTransporte.objects.create(
        nombre="Bogotá", valor_recorrido=6000, vigente_desde="2026-1"
    )
    datos = {"ben-otros": ["transporte"], "dias_clase": ["lunes"], "nequi": "3001112233"}
    _guardar(client, borrador, _datos_post(**datos, municipio_destino="Bogotá, D.C."))
    assert borrador.beneficios.get(tipo="transporte").destino == tarifa


def test_fases_avanzan_en_orden_y_la_de_valores_depende_de_beneficios(client, borrador):
    respuesta = client.post(_url(borrador, "datos"), _datos_post())
    assert respuesta.url.endswith("?fase=hogar")
    client.post(_url(borrador, "beneficios"), {"ben-modalidad": "", "ben-otros": []})
    claves = [c for c, _ in formulario.fases_que_aplican(borrador)]
    assert "valores" not in claves
    client.post(_url(borrador, "beneficios"), {"ben-otros": ["transporte"]})
    assert "valores" in [c for c, _ in formulario.fases_que_aplican(borrador)]


def test_guardar_una_fase_no_borra_las_otras(client, borrador):
    _guardar(client, borrador, _datos_post())
    client.post(_url(borrador, "hogar"), _datos_post(estrato="3"))
    f = FormularioSolicitud.objects.get(postulacion=borrador)
    assert f.estrato == 3
    assert f.eps == "Salud Total EPS"
    assert f.declaraciones == [True] * 6
    assert formulario.faltantes(borrador) == []


def test_guardar_y_salir_vuelve_a_la_postulacion(client, borrador):
    respuesta = client.post(_url(borrador, "datos"), {"eps": "Salud Total EPS", "accion": "salir"})
    assert respuesta.url == reverse("portal:postulacion", args=[borrador.pk])


def _guardar_beneficios(client, borrador, **datos):
    return client.post(_url(borrador, "beneficios"), datos)


def test_beneficios_linea_mas_subsidio_se_guarda(client, borrador):
    datos = {"ben-modalidad": "linea_2", "ben-otros": ["transporte"]}
    _guardar_beneficios(client, borrador, **datos)
    assert set(borrador.beneficios.values_list("tipo", flat=True)) == {"matricula", "transporte"}


def test_beneficios_dos_subsidios_se_guardan(client, borrador):
    _guardar_beneficios(client, borrador, **{"ben-otros": ["transporte", "sostenimiento"]})
    assert set(borrador.beneficios.values_list("tipo", flat=True)) == {
        "transporte",
        "sostenimiento",
    }


def test_beneficios_linea_y_dos_subsidios_no_se_guardan(client, borrador):
    respuesta = _guardar_beneficios(
        client, borrador, **{"ben-modalidad": "linea_2", "ben-otros": ["transporte", "movilidad"]}
    )
    assert "Puede pedir máximo dos beneficios" in respuesta.content.decode()
    assert set(borrador.beneficios.values_list("tipo", flat=True)) == {"matricula"}


def test_crear_postulacion_con_tres_beneficios_falla(persona, convocatoria, requisitos):
    with pytest.raises(servicios.ReglaIncumplida):
        servicios.crear_postulacion(
            persona, convocatoria, ["matricula", "transporte", "sostenimiento"]
        )


def test_cambiar_beneficios_con_tres_falla(borrador):
    with pytest.raises(servicios.ReglaIncumplida):
        servicios.cambiar_beneficios(borrador, ["matricula", "transporte", "sostenimiento"])


def test_postulacion_vieja_con_tres_beneficios_marca_pendiente(borrador):
    FormularioSolicitud.objects.get_or_create(postulacion=borrador)
    for tipo in ("transporte", "sostenimiento"):
        borrador.beneficios.create(tipo=tipo)
    falta = formulario.faltantes_por_fase(borrador)["beneficios"]
    assert "Elija máximo dos beneficios" in falta


def test_fase_beneficios_muestra_ayuda_y_aviso(client, borrador):
    html = client.get(_url(borrador, "beneficios")).content.decode()
    assert AYUDA_BENEFICIOS["linea_2"] in html
    assert AYUDA_BENEFICIOS["transporte"] in html
    assert "Elija máximo dos beneficios." in html


def test_eps_se_elige_de_la_lista(client, borrador):
    pagina = client.get(_url(borrador, "datos")).content.decode()
    assert '<select name="eps"' in pagina
    assert "Nueva EPS" in pagina
    respuesta = client.post(_url(borrador, "datos"), _datos_post(eps="EPS Inventada"))
    assert respuesta.status_code == 200
    assert "EPS Inventada" not in FormularioSolicitud.objects.get(postulacion=borrador).eps


def test_sin_eps_no_pide_afiliacion(client, borrador):
    from apps.postulaciones.opciones import Eps

    _guardar(client, borrador, _datos_post(eps=Eps.NINGUNA, afiliacion_eps="cotizante"))
    f = FormularioSolicitud.objects.get(postulacion=borrador)
    assert f.eps == Eps.NINGUNA
    assert f.afiliacion_eps == ""
    assert not any("EPS" in x for x in formulario.faltantes_por_fase(borrador)["datos"])


def test_ninguno_no_se_combina_con_otro_apoyo(client, borrador):
    respuesta = client.post(_url(borrador, "datos"), _datos_post(otros_apoyos=["ninguno", "beca"]))
    assert "Si marca Ninguno, no marque otra opción." in respuesta.content.decode()


def test_otros_apoyos_es_obligatorio(client, borrador):
    _guardar(client, borrador, _datos_post(otros_apoyos=[]))
    falta = formulario.faltantes_por_fase(borrador)["datos"]
    assert "Otros subsidios o apoyos que recibe (o Ninguno)" in falta


def test_categoria_sisben_tiene_ayuda_y_se_valida(client, borrador):
    pagina = client.get(_url(borrador, "datos")).content.decode()
    assert "www.sisben.gov.co" in pagina
    assert 'aria-label="Qué es: Categoría del SISBÉN"' in pagina
    _guardar(client, borrador, _datos_post(sisben_categoria=" c 11 "))
    assert FormularioSolicitud.objects.get(postulacion=borrador).sisben_categoria == "C11"
    for malo in ("C19", "E1", "11", "A0"):
        respuesta = client.post(_url(borrador, "datos"), _datos_post(sisben_categoria=malo))
        assert "por ejemplo B4 o C11" in respuesta.content.decode()
    assert FormularioSolicitud.objects.get(postulacion=borrador).sisben_categoria == "C11"


def test_grupo_poblacional_ninguno_no_pide_autorizacion(client, borrador):
    _guardar(client, borrador, _datos_post(grupos_poblacionales=["ninguno"]))
    f = FormularioSolicitud.objects.get(postulacion=borrador)
    assert f.grupos_poblacionales == ["ninguno"]
    assert f.autoriza_datos_sensibles is False
    assert not any(
        "grupo poblacional" in x for x in formulario.faltantes_por_fase(borrador)["datos"]
    )
    respuesta = client.post(
        _url(borrador, "datos"),
        _datos_post(grupos_poblacionales=["ninguno", "victima"], autoriza_datos_sensibles="on"),
    )
    assert (
        "Si marca Ninguno o Prefiero no responder, no marque otra opción."
        in respuesta.content.decode()
    )


def test_grupo_poblacional_es_obligatorio_y_se_puede_no_responder(client, borrador):
    _guardar(client, borrador, _datos_post(grupos_poblacionales=[]))
    falta = formulario.faltantes_por_fase(borrador)["datos"]
    assert "Grupo poblacional (o Ninguno, o Prefiero no responder)" in falta
    _guardar(client, borrador, _datos_post(grupos_poblacionales=["no_responde"]))
    f = FormularioSolicitud.objects.get(postulacion=borrador)
    assert f.grupos_poblacionales == ["no_responde"]
    assert f.autoriza_datos_sensibles is False
    assert not formulario.faltantes_por_fase(borrador)["datos"]


@pytest.mark.parametrize(
    ("escrito", "guardado"),
    [("4,2", "4.20"), ("4.2", "4.20"), (" 4,25 ", "4.25"), ("5", "5.00"), ("", None)],
)
def test_promedio_de_once_acepta_coma_o_punto(client, borrador, escrito, guardado):
    client.post(_url(borrador, "estudios"), _datos_post(promedio_once=escrito))
    promedio = FormularioSolicitud.objects.get(postulacion=borrador).promedio_once
    assert promedio == (Decimal(guardado) if guardado else None)


@pytest.mark.parametrize("escrito", ["42", "84", "5,1", "-1", "4,256", "4,2,1", "cuatro", "NaN"])
def test_promedio_de_once_invalido_muestra_un_ejemplo(client, borrador, escrito):
    respuesta = client.post(_url(borrador, "estudios"), _datos_post(promedio_once=escrito))
    assert respuesta.status_code == 200
    assert MENSAJE_PROMEDIO_INVALIDO in respuesta.content.decode()
    formulario_guardado = FormularioSolicitud.objects.filter(postulacion=borrador).first()
    assert formulario_guardado is None or formulario_guardado.promedio_once is None


def test_promedio_de_once_muestra_el_ejemplo_y_lo_guardado_con_coma(client, borrador):
    pagina = client.get(_url(borrador, "estudios")).content.decode()
    assert 'placeholder="Ej.: 4,2"' in pagina
    client.post(_url(borrador, "estudios"), _datos_post(promedio_once="4,2"))
    assert 'value="4,20"' in client.get(_url(borrador, "estudios")).content.decode()
