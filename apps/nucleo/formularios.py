from django import forms

from .models import TipoDocumentoIdentidad

# En el ingreso solo se aceptan los documentos de los estudiantes de Tocancipá.
TIPOS_INGRESO = [
    (TipoDocumentoIdentidad.CC, TipoDocumentoIdentidad.CC.label),
    (TipoDocumentoIdentidad.TI, TipoDocumentoIdentidad.TI.label),
]


class DocumentoForm(forms.Form):
    tipo_documento = forms.ChoiceField(label="Tipo de documento", choices=TIPOS_INGRESO)
    numero_documento = forms.RegexField(
        label="Número de documento",
        regex=r"^[0-9][0-9. ]{4,19}$",
        error_messages={"invalid": "Escriba solo números, sin letras."},
        widget=forms.TextInput(attrs={"autocomplete": "off", "inputmode": "numeric"}),
    )

    def clean_numero_documento(self) -> str:
        numero = self.cleaned_data["numero_documento"]
        digitos = "".join(ch for ch in numero if ch.isdigit())
        if not 5 <= len(digitos) <= 11:
            raise forms.ValidationError("El documento debe tener entre 5 y 11 números.")
        return digitos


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
