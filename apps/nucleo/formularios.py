from django import forms

from .models import TipoDocumentoIdentidad


class DocumentoForm(forms.Form):
    tipo_documento = forms.ChoiceField(label="Tipo de documento", choices=TipoDocumentoIdentidad)
    numero_documento = forms.RegexField(
        label="Número de documento",
        regex=r"^[0-9A-Za-z.\- ]{5,20}$",
        error_messages={"invalid": "Escriba el número sin espacios ni puntos."},
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )


class IngresoForm(DocumentoForm):
    correo = forms.EmailField(label="Correo electrónico", max_length=254)


class CodigoForm(forms.Form):
    codigo = forms.RegexField(
        label="Código de 6 dígitos",
        regex=r"^\s*\d{6}\s*$",
        error_messages={"invalid": "Escriba los 6 dígitos que llegaron a su correo."},
        widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "one-time-code"}),
    )


class VincularForm(forms.Form):
    """El documento ya lo escribió al ingresar; aquí solo completa sus datos."""

    fecha_nacimiento = forms.DateField(
        label="Fecha de nacimiento", widget=forms.DateInput(attrs={"type": "date"})
    )
    fecha_expedicion = forms.DateField(
        label="Fecha de expedición del documento", widget=forms.DateInput(attrs={"type": "date"})
    )
    nombres = forms.CharField(max_length=120)
    apellidos = forms.CharField(max_length=120)
    acepta_tratamiento_datos = forms.BooleanField(
        label="Autorizo el tratamiento de mis datos personales según la Ley 1581 de 2012",
        required=True,
    )


class ConfirmarForm(forms.Form):
    acepta_tratamiento_datos = forms.BooleanField(
        label="Autorizo el tratamiento de mis datos personales según la Ley 1581 de 2012",
        required=True,
    )
