from django import forms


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
