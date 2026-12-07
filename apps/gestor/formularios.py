from django import forms

from apps.catalogos.models import DestinoTransporte
from apps.convocatorias.models import Regimen, ReglaCalculo, Tramite
from apps.postulaciones.models import BeneficioSolicitado, EstadoDocumento

D = EstadoDocumento


class RevisionForm(forms.Form):
    estado = forms.ChoiceField(
        label="Resultado",
        choices=[
            (D.CUMPLE, "Cumple"),
            (D.SUBSANABLE, "Subsanable (el estudiante corrige)"),
            (D.NO_CUMPLE, "No cumple"),
        ],
        widget=forms.RadioSelect,
    )
    comentario = forms.CharField(
        label="Observación para el estudiante",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class TramiteForm(forms.Form):
    tramite = forms.ChoiceField(label="Trámite", choices=Tramite.choices)
    regimen = forms.ModelChoiceField(label="Régimen", queryset=Regimen.objects.all())
    motivo = forms.CharField(
        label="Motivo de la corrección",
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text="Queda en la auditoría. Ej.: tuvo beneficio en 2025-2 según la base histórica.",
    )


class CalculoForm(forms.ModelForm):
    class Meta:
        model = BeneficioSolicitado
        fields = [
            "regla",
            "valor_matricula",
            "porcentaje_ies",
            "porcentaje",
            "destino",
            "dias_semana",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        beneficio = self.instance
        self.fields["regla"].queryset = ReglaCalculo.objects.filter(
            regimen=beneficio.postulacion.regimen, beneficio=beneficio.tipo
        )
        self.fields["destino"].queryset = DestinoTransporte.objects.filter(
            vigente_desde__lte=beneficio.postulacion.convocatoria.periodo
        )
        self.fields["dias_semana"].validators.append(_entre(1, 6))
        for campo in ("valor_matricula", "porcentaje_ies", "porcentaje"):
            self.fields[campo].min_value = 0
        if beneficio.tipo != "transporte":
            del self.fields["destino"]
            del self.fields["dias_semana"]
        else:
            formulario = getattr(beneficio.postulacion, "formulario", None)
            ciudad = formulario.ciudad_destino if formulario else None
            if ciudad:
                self.fields["destino"].label = "Tarifa de transporte"
                self.fields["destino"].help_text = (
                    f"Ciudad declarada por el estudiante: {ciudad}. Si no hay tarifa para ella, "
                    "créela en Administración › Destinos de transporte."
                )


def _entre(minimo: int, maximo: int):
    def validar(valor):
        if valor is not None and not minimo <= valor <= maximo:
            raise forms.ValidationError(f"Debe estar entre {minimo} y {maximo}")

    return validar
