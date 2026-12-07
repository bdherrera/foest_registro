import re

from django import forms

from apps.nucleo.models import Contacto


class RadicadoForm(forms.Form):
    numero_radicado = forms.CharField(
        label="Número de radicado (sticker de la Alcaldía)",
        max_length=40,
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )
    fecha_radicado = forms.DateField(
        label="Fecha del radicado", widget=forms.DateInput(attrs={"type": "date"})
    )
    numero_carpeta = forms.CharField(
        label="Número de carpeta (si lo tiene)", max_length=20, required=False
    )


class ContactoForm(forms.ModelForm):
    class Meta:
        model = Contacto
        fields = ["correo_1", "correo_2", "celular_1", "celular_2", "direccion", "sector"]
        labels = {
            "correo_1": "Correo principal",
            "correo_2": "Otro correo (opcional)",
            "celular_1": "Celular",
            "celular_2": "Otro teléfono (opcional)",
            "direccion": "Dirección de residencia",
            "sector": "Vereda o sector (opcional)",
        }
        widgets = {
            "celular_1": forms.TextInput(attrs={"inputmode": "tel", "autocomplete": "tel"}),
            "celular_2": forms.TextInput(attrs={"inputmode": "tel"}),
            "direccion": forms.TextInput(attrs={"autocomplete": "street-address"}),
        }

    def clean_celular_1(self):
        return _telefono(self.cleaned_data["celular_1"], obligatorio=True)

    def clean_celular_2(self):
        return _telefono(self.cleaned_data["celular_2"], obligatorio=False)


def _telefono(valor: str, obligatorio: bool) -> str:
    digitos = re.sub(r"\D", "", valor or "")
    if not digitos and not obligatorio:
        return ""
    if not 7 <= len(digitos) <= 10:
        raise forms.ValidationError("Escriba un número de 7 a 10 dígitos")
    return digitos


class ConfirmarEnvioForm(forms.Form):
    declaro = forms.BooleanField(
        label="Declaro que la información es verdadera, que conservo los documentos físicos de "
        "todo lo que cargué y que radicaré la carpeta en la Alcaldía.",
    )
