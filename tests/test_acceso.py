"""Ingreso con documento, correo y código, y vinculación con la persona."""

import datetime
import re

import pytest
from django.core import mail
from django.core.cache import cache
from django.urls import reverse

from apps.nucleo import acceso, roles
from apps.nucleo.models import CodigoAcceso, Persona, RegistroAuditoria, Usuario
from tests.conftest import crear_usuario


@pytest.fixture(autouse=True)
def _limpiar_cache():
    cache.clear()


def _codigo_enviado() -> str:
    return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)


def _datos(**cambios):
    base = {
        "tipo_documento": "CC",
        "numero_documento": "1000000002",
        "fecha_nacimiento": datetime.date(2005, 1, 2),
        "fecha_expedicion": datetime.date(2023, 1, 10),
        "nombres": "Luis",
        "apellidos": "Ficticio",
    }
    base.update(cambios)
    return acceso.DatosVinculacion(**base)


@pytest.mark.django_db
def test_correo_de_codigo_incluye_version_html_y_texto():
    acceso.solicitar_codigo("beneficiario@ejemplo.com", None)

    assert len(mail.outbox) == 1
    mensaje = mail.outbox[0]
    assert mensaje.subject == "Su código de ingreso a FOEST"
    codigo = _codigo_enviado()
    assert "10 minutos" in mensaje.body
    [(html, mime)] = mensaje.alternatives
    assert mime == "text/html"
    assert codigo in html
    assert "Alcaldía de Tocancipá" in html
    assert "10 minutos" in html


@pytest.mark.django_db
def test_codigo_correcto_crea_cuenta_de_beneficiario():
    acceso.solicitar_codigo("Nuevo@Ejemplo.com", "10.0.0.1")
    assert not Usuario.objects.filter(email="nuevo@ejemplo.com").exists()
    usuario = acceso.validar_codigo("nuevo@ejemplo.com", _codigo_enviado())
    assert usuario.correo_verificado
    assert usuario.tiene_rol(roles.BENEFICIARIO)
    assert not usuario.has_usable_password()


@pytest.mark.django_db
def test_no_se_guarda_el_codigo_en_claro():
    acceso.solicitar_codigo("a@ejemplo.com", None)
    registro = CodigoAcceso.objects.get()
    assert _codigo_enviado() not in registro.huella


@pytest.mark.django_db
def test_codigo_es_de_un_solo_uso():
    acceso.solicitar_codigo("a@ejemplo.com", None)
    codigo = _codigo_enviado()
    acceso.validar_codigo("a@ejemplo.com", codigo)
    with pytest.raises(acceso.CodigoInvalido):
        acceso.validar_codigo("a@ejemplo.com", codigo)


@pytest.mark.django_db
def test_codigo_vencido_no_sirve():
    acceso.solicitar_codigo("a@ejemplo.com", None)
    CodigoAcceso.objects.update(expira_en=datetime.datetime(2020, 1, 1, tzinfo=datetime.UTC))
    with pytest.raises(acceso.CodigoInvalido, match="venció"):
        acceso.validar_codigo("a@ejemplo.com", _codigo_enviado())


@pytest.mark.django_db
def test_cinco_intentos_fallidos_anulan_el_codigo():
    acceso.solicitar_codigo("a@ejemplo.com", None)
    codigo = _codigo_enviado()
    errado = "000000" if codigo != "000000" else "111111"
    for _ in range(acceso.MAX_INTENTOS):
        with pytest.raises(acceso.CodigoInvalido):
            acceso.validar_codigo("a@ejemplo.com", errado)
    with pytest.raises(acceso.CodigoInvalido):
        acceso.validar_codigo("a@ejemplo.com", codigo)


@pytest.mark.django_db
def test_pedir_un_codigo_nuevo_anula_el_anterior():
    acceso.solicitar_codigo("a@ejemplo.com", None)
    viejo = _codigo_enviado()
    acceso.solicitar_codigo("a@ejemplo.com", None)
    nuevo = _codigo_enviado()
    if viejo != nuevo:
        with pytest.raises(acceso.CodigoInvalido):
            acceso.validar_codigo("a@ejemplo.com", viejo)
    assert acceso.validar_codigo("a@ejemplo.com", nuevo)


@pytest.mark.django_db
def test_limite_de_codigos_por_correo():
    for _ in range(acceso.MAX_CODIGOS_POR_CORREO):
        acceso.solicitar_codigo("a@ejemplo.com", None)
    with pytest.raises(acceso.LimiteExcedido):
        acceso.solicitar_codigo("a@ejemplo.com", None)


@pytest.mark.django_db
def test_limite_de_codigos_por_ip():
    for i in range(acceso.MAX_CODIGOS_POR_IP):
        acceso.solicitar_codigo(f"p{i}@ejemplo.com", "10.0.0.9")
    with pytest.raises(acceso.LimiteExcedido):
        acceso.solicitar_codigo("otro@ejemplo.com", "10.0.0.9")


@pytest.mark.django_db
@pytest.mark.parametrize("rol", roles.PERSONAL_FOEST)
def test_personal_foest_no_ingresa_por_codigo(rol):
    crear_usuario("staff@ejemplo.com", rol)
    acceso.solicitar_codigo("staff@ejemplo.com", None)
    assert mail.outbox == []
    assert not CodigoAcceso.objects.exists()


@pytest.mark.django_db
def test_vincula_persona_nueva(beneficiario):
    persona = acceso.vincular_persona(beneficiario, _datos(numero_documento="1.000.000.002"))
    assert persona.numero_documento == "1000000002"
    assert persona.usuario == beneficiario
    assert persona.autorizacion_datos_version == acceso.VERSION_AUTORIZACION_DATOS


@pytest.mark.django_db
def test_vincula_persona_importada_si_las_fechas_coinciden(beneficiario):
    importada = Persona.objects.create(
        tipo_documento="CC",
        numero_documento="1000000002",
        nombres="Luis",
        apellidos="Ficticio",
        fecha_nacimiento=datetime.date(2005, 1, 2),
    )
    persona = acceso.vincular_persona(beneficiario, _datos())
    assert persona.pk == importada.pk
    assert persona.fecha_expedicion == datetime.date(2023, 1, 10)


@pytest.mark.django_db
def test_rechaza_si_las_fechas_no_coinciden(beneficiario):
    Persona.objects.create(
        tipo_documento="CC",
        numero_documento="1000000002",
        nombres="Luis",
        apellidos="Ficticio",
        fecha_nacimiento=datetime.date(2005, 1, 2),
    )
    with pytest.raises(acceso.VinculacionRechazada):
        acceso.vincular_persona(beneficiario, _datos(fecha_nacimiento=datetime.date(2005, 1, 3)))
    assert RegistroAuditoria.objects.filter(accion="persona.vinculacion_rechazada").exists()


@pytest.mark.django_db
def test_rechaza_persona_importada_sin_fechas(beneficiario):
    Persona.objects.create(
        tipo_documento="CC", numero_documento="1000000002", nombres="L", apellidos="F"
    )
    with pytest.raises(acceso.VinculacionRechazada):
        acceso.vincular_persona(beneficiario, _datos())


@pytest.mark.django_db
def test_rechaza_persona_que_ya_tiene_cuenta(persona, otro_beneficiario):
    with pytest.raises(acceso.VinculacionRechazada):
        acceso.vincular_persona(
            otro_beneficiario,
            _datos(
                numero_documento=persona.numero_documento,
                fecha_nacimiento=persona.fecha_nacimiento,
                fecha_expedicion=persona.fecha_expedicion,
            ),
        )
    persona.refresh_from_db()
    assert persona.usuario.email == "ana@ejemplo.com"


@pytest.mark.django_db
def test_flujo_completo_por_las_vistas(client):
    respuesta = client.post(
        reverse("acceso:ingreso"),
        {
            "tipo_documento": "CC",
            "numero_documento": "1.000.000.003",
            "correo": "flujo@ejemplo.com",
        },
    )
    assert respuesta.url == reverse("acceso:codigo")
    respuesta = client.post(reverse("acceso:codigo"), {"codigo": _codigo_enviado()})
    assert respuesta.url == reverse("acceso:vincular")
    assert client.get(reverse("portal:inicio")).url == reverse("acceso:vincular")
    respuesta = client.post(
        reverse("acceso:vincular"),
        {
            "fecha_nacimiento": "2005-01-02",
            "fecha_expedicion": "2023-01-10",
            "nombres": "Flujo",
            "apellidos": "Prueba",
            "acepta_tratamiento_datos": "on",
        },
    )
    assert respuesta.url == reverse("portal:inicio")
    assert client.get(reverse("portal:inicio")).status_code == 200
    persona = Persona.objects.get(usuario__email="flujo@ejemplo.com")
    assert (persona.tipo_documento, persona.numero_documento) == ("CC", "1000000003")


@pytest.mark.django_db
def test_ingreso_exige_documento(client):
    respuesta = client.post(reverse("acceso:ingreso"), {"correo": "a@ejemplo.com"})
    assert respuesta.status_code == 200
    assert not mail.outbox


@pytest.mark.django_db
def test_portal_exige_sesion(client):
    respuesta = client.get(reverse("portal:inicio"))
    assert respuesta.status_code == 302
    assert respuesta.url.startswith(reverse("acceso:ingreso"))


@pytest.mark.django_db
def test_codigo_sin_correo_en_sesion_vuelve_al_ingreso(client):
    assert client.get(reverse("acceso:codigo")).url == reverse("acceso:ingreso")


def test_portada_muestra_convocatoria_y_boton_de_postulaciones(client, convocatoria):
    respuesta = client.get("/")
    contenido = respuesta.content.decode()
    assert respuesta.status_code == 200
    assert f"FOEST {convocatoria.periodo}" in contenido
    assert f'href="{reverse("portal:inicio")}">Postulaciones</a>' in contenido


def test_portada_sin_convocatoria_abierta(client, db):
    respuesta = client.get("/")
    assert "No hay convocatoria abierta" in respuesta.content.decode()


# --- Correo ya registrado en FOEST: confirmar con un botón ----------------------------------


def _registrada(correo="registrada@ejemplo.com", numero="1000000077"):
    from apps.nucleo.models import Contacto

    persona = Persona.objects.create(
        tipo_documento="CC",
        numero_documento=numero,
        nombres="Marta",
        apellidos="Importada",
        fecha_nacimiento=datetime.date(2003, 4, 5),
    )
    Contacto.objects.create(
        persona=persona, correo_1=correo, celular_1="3000000000", direccion="Calle 1"
    )
    return persona


def _entrar(client, correo, numero="1000000077", tipo="CC"):
    client.post(
        reverse("acceso:ingreso"),
        {"tipo_documento": tipo, "numero_documento": numero, "correo": correo},
    )
    return client.post(reverse("acceso:codigo"), {"codigo": _codigo_enviado()})


@pytest.mark.django_db
def test_correo_registrado_solo_pide_confirmar(client):
    persona = _registrada()
    respuesta = _entrar(client, "Registrada@Ejemplo.com")
    assert respuesta.url == reverse("acceso:confirmar")
    pagina = client.get(reverse("acceso:confirmar")).content.decode()
    assert "M**** I********" in pagina
    assert "CC 1000000077" in pagina
    respuesta = client.post(reverse("acceso:confirmar"), {"acepta_tratamiento_datos": "on"})
    assert respuesta.url == reverse("portal:inicio")
    persona.refresh_from_db()
    assert persona.usuario.email == "registrada@ejemplo.com"
    assert persona.autorizacion_datos_fecha is not None
    assert RegistroAuditoria.objects.filter(accion="persona.vinculada_por_correo").exists()


@pytest.mark.django_db
def test_confirmar_exige_autorizacion_de_datos(client):
    persona = _registrada()
    _entrar(client, "registrada@ejemplo.com")
    client.post(reverse("acceso:confirmar"), {})
    persona.refresh_from_db()
    assert persona.usuario is None


@pytest.mark.django_db
def test_correo_compartido_por_dos_personas_confirma_la_del_documento(client):
    _registrada(numero="1000000077")
    segunda = _registrada(numero="1000000078")
    assert _entrar(client, "registrada@ejemplo.com", "1000000078").url == reverse(
        "acceso:confirmar"
    )
    client.post(reverse("acceso:confirmar"), {"acepta_tratamiento_datos": "on"})
    segunda.refresh_from_db()
    assert segunda.usuario.email == "registrada@ejemplo.com"


@pytest.mark.django_db
def test_correo_registrado_con_otro_documento_usa_el_formulario(client):
    persona = _registrada(numero="1000000077")
    assert _entrar(client, "registrada@ejemplo.com", "1000000099").url == reverse("acceso:vincular")
    assert client.get(reverse("acceso:confirmar")).url == reverse("acceso:vincular")
    persona.refresh_from_db()
    assert persona.usuario is None


@pytest.mark.django_db
def test_documento_registrado_con_otro_correo_pide_fechas(client):
    persona = _registrada(correo="otro@ejemplo.com")
    assert _entrar(client, "nuevo@ejemplo.com").url == reverse("acceso:vincular")
    datos = {
        "fecha_nacimiento": "2003-04-05",
        "fecha_expedicion": "2021-04-06",
        "nombres": "Marta",
        "apellidos": "Importada",
        "acepta_tratamiento_datos": "on",
    }
    client.post(reverse("acceso:vincular"), {**datos, "fecha_nacimiento": "2003-04-06"})
    persona.refresh_from_db()
    assert persona.usuario is None
    assert client.post(reverse("acceso:vincular"), datos).url == reverse("portal:inicio")
    persona.refresh_from_db()
    assert persona.usuario.email == "nuevo@ejemplo.com"


@pytest.mark.django_db
def test_persona_que_ya_tiene_cuenta_no_se_ofrece(client, beneficiario):
    persona = _registrada()
    persona.usuario = beneficiario
    persona.save()
    assert _entrar(client, "registrada@ejemplo.com").url == reverse("acceso:ingreso")


@pytest.mark.django_db
def test_la_segunda_vez_entra_directo(client):
    _registrada()
    _entrar(client, "registrada@ejemplo.com")
    client.post(reverse("acceso:confirmar"), {"acepta_tratamiento_datos": "on"})
    client.logout()
    assert _entrar(client, "registrada@ejemplo.com").url == reverse("portal:inicio")


# --- El documento debe corresponder a la cuenta del correo ------------------------------------


@pytest.mark.django_db
def test_cuenta_vinculada_entra_con_su_documento(client, persona):
    respuesta = _entrar(client, "ana@ejemplo.com", "1.000.000.001")
    assert respuesta.url == reverse("portal:inicio")


@pytest.mark.django_db
def test_cuenta_vinculada_con_otro_documento_no_entra(client, persona):
    respuesta = _entrar(client, "ana@ejemplo.com", "1000000999")
    assert respuesta.url == reverse("acceso:ingreso")
    assert client.get(reverse("portal:inicio")).status_code == 302
    pagina = client.get(reverse("acceso:ingreso")).content.decode()
    assert "registrado con otro documento" in pagina
    assert RegistroAuditoria.objects.filter(accion="acceso.documento_no_corresponde").exists()


@pytest.mark.django_db
def test_cuenta_vinculada_entra_con_su_documento_anterior(client, persona):
    from apps.nucleo.models import DocumentoIdentidadHistorico

    DocumentoIdentidadHistorico.objects.create(
        persona=persona,
        tipo_documento="TI",
        numero_documento="98031512345",
        fecha_cambio=datetime.date(2022, 3, 20),
    )
    respuesta = _entrar(client, "ana@ejemplo.com", "98031512345", tipo="TI")
    assert respuesta.url == reverse("portal:inicio")


@pytest.mark.django_db
def test_documento_con_cuenta_de_otro_correo_no_entra(client, persona):
    respuesta = _entrar(client, "intruso@ejemplo.com", persona.numero_documento)
    assert respuesta.url == reverse("acceso:ingreso")
    pagina = client.get(reverse("acceso:ingreso")).content.decode()
    assert "ya tiene una cuenta con otro correo" in pagina
    assert client.get(reverse("portal:inicio")).status_code == 302


@pytest.mark.django_db
def test_ti_registrada_entra_con_cc_del_mismo_numero(client):
    persona = _registrada()
    Persona.objects.filter(pk=persona.pk).update(tipo_documento="TI")
    assert _entrar(client, "registrada@ejemplo.com", tipo="CC").url == reverse("acceso:confirmar")
    client.post(reverse("acceso:confirmar"), {"acepta_tratamiento_datos": "on"})
    persona.refresh_from_db()
    assert persona.tipo_documento == "CC"
    previo = persona.documentos_previos.get()
    assert (previo.tipo_documento, previo.numero_documento) == ("TI", "1000000077")


@pytest.mark.django_db
def test_sesion_sin_documento_vuelve_a_ingresar(client, beneficiario):
    client.force_login(beneficiario)
    assert client.get(reverse("acceso:vincular")).url == reverse("acceso:ingreso")
    assert client.get(reverse("portal:inicio")).status_code == 302


@pytest.mark.django_db
@pytest.mark.parametrize("tipo", ["CE", "PPT"])
def test_ingreso_solo_acepta_cedula_o_tarjeta_de_identidad(client, tipo):
    respuesta = client.post(
        reverse("acceso:ingreso"),
        {"tipo_documento": tipo, "numero_documento": "1000000002", "correo": "a@ejemplo.com"},
    )
    assert respuesta.status_code == 200
    assert "tipo_documento" in respuesta.context["form"].errors
    assert not mail.outbox


@pytest.mark.django_db
@pytest.mark.parametrize("numero", ["123Q33463", "ABC12345", "1234", "123456789012"])
def test_ingreso_rechaza_documentos_con_letras_o_de_largo_invalido(client, numero):
    respuesta = client.post(
        reverse("acceso:ingreso"),
        {"tipo_documento": "CC", "numero_documento": numero, "correo": "a@ejemplo.com"},
    )
    assert respuesta.status_code == 200
    assert "numero_documento" in respuesta.context["form"].errors
    assert not mail.outbox


@pytest.mark.django_db
def test_ingreso_acepta_tarjeta_de_identidad_con_puntos(client):
    respuesta = client.post(
        reverse("acceso:ingreso"),
        {"tipo_documento": "TI", "numero_documento": "1.012.345.678", "correo": "ti@ejemplo.com"},
    )
    assert respuesta.status_code == 302
    assert client.session["acceso_documento"] == {"tipo": "TI", "numero": "1012345678"}
