import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group

from apps.nucleo import roles


@pytest.mark.django_db
def test_crea_usuario_con_correo_normalizado():
    usuario = get_user_model().objects.create_user("Beneficiario@Ejemplo.COM", "clave-larga-segura")
    assert usuario.email == "beneficiario@ejemplo.com"
    assert usuario.check_password("clave-larga-segura")
    assert not usuario.is_staff
    assert not usuario.correo_verificado


@pytest.mark.django_db
def test_correo_es_obligatorio():
    with pytest.raises(ValueError):
        get_user_model().objects.create_user("", "clave")


@pytest.mark.django_db
def test_existen_los_cuatro_roles():
    assert set(Group.objects.values_list("name", flat=True)) >= set(roles.TODOS)


@pytest.mark.django_db
def test_beneficiario_no_es_personal_foest():
    usuario = get_user_model().objects.create_user("b@ejemplo.com", "clave-larga-segura")
    usuario.groups.add(Group.objects.get(name=roles.BENEFICIARIO))
    assert usuario.tiene_rol(roles.BENEFICIARIO)
    assert not usuario.es_personal_foest


@pytest.mark.django_db
def test_revisor_es_personal_foest():
    usuario = get_user_model().objects.create_user("r@ejemplo.com", "clave-larga-segura")
    usuario.groups.add(Group.objects.get(name=roles.REVISOR))
    assert usuario.es_personal_foest
