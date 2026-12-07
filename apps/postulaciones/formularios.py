import re

from django import forms

from apps.convocatorias.models import Tramite
from apps.nucleo.models import Contacto

from .models import DatosAcademicos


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


class DatosAcademicosForm(forms.ModelForm):
    class Meta:
        model = DatosAcademicos
        fields = [
            "programa_texto",
            "semestre",
            "promedio",
            "materias_inscritas",
            "materias_perdidas",
        ]
        labels = {
            "programa_texto": "Institución y programa",
            "semestre": "Semestre que va a cursar",
            "promedio": "Promedio del último semestre cursado (0 a 5)",
            "materias_inscritas": "Materias inscritas en el último semestre",
            "materias_perdidas": "Materias perdidas en el último semestre",
        }
        help_texts = {"programa_texto": "Por ejemplo: Universidad de Cundinamarca · Enfermería"}
        widgets = {
            "promedio": forms.NumberInput(attrs={"step": "0.01", "inputmode": "decimal"}),
        }

    def __init__(self, *args, tramite: str = Tramite.PRIMERA_VEZ, **kwargs):
        super().__init__(*args, **kwargs)
        self.tramite = tramite
        self.fields["programa_texto"].required = True
        if tramite == Tramite.PRIMERA_VEZ:
            # Primera vez: aún no hay semestre cursado con FOEST.
            for campo in ("promedio", "materias_inscritas", "materias_perdidas"):
                self.fields[campo].label += " (si ya estudió)"

    def clean(self):
        datos = super().clean()
        if self.tramite != Tramite.PRIMERA_VEZ and datos.get("promedio") is None:
            self.add_error("promedio", "En renovación y reintegro el promedio es obligatorio")
        inscritas, perdidas = datos.get("materias_inscritas"), datos.get("materias_perdidas")
        if inscritas is not None and perdidas is not None and perdidas > inscritas:
            self.add_error("materias_perdidas", "No puede ser mayor que las inscritas")
        return datos


class ConfirmarEnvioForm(forms.Form):
    declaro = forms.BooleanField(
        label="Declaro que la información es verdadera, que conservo los documentos físicos de "
        "todo lo que cargué y que radicaré la carpeta en la Alcaldía.",
    )
