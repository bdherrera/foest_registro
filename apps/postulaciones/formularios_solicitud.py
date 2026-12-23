"""Formularios del GE-F041 en línea. Se pueden guardar a medias; lo obligatorio se exige al
enviar (``formulario.faltantes``)."""

from __future__ import annotations

import re

from django import forms

from apps.catalogos.models import Municipio, NivelFormacion, Programa

from .importador import normalizar
from .models import (
    DatosAcademicos,
    FormularioSolicitud,
    ModalidadBeneficio,
    NivelEstudio,
)
from .opciones import (
    MAXIMO_BENEFICIOS,
    OTROS_SUBSIDIOS,
    DiaSemana,
    Eps,
    GrupoPoblacional,
    GrupoSisben,
    OtroApoyo,
)
from .textos import (
    AUTORIZACION_DATOS_SENSIBLES,
    AYUDA_BENEFICIOS,
    AYUDA_CAMPOS,
    DECLARACIONES,
    MENSAJE_GRUPO_UNICO,
    MENSAJE_MAXIMO,
    MENSAJE_NINGUNO_CON_OTRO,
    MENSAJE_PROMEDIO_INVALIDO,
    MENSAJE_SISBEN_INVALIDO,
    NOTAS_CAMPOS,
)


def _poner_notas(form: forms.BaseForm) -> None:
    """Pone a cada campo su nota (debajo) y su ayuda (con "?") desde ``textos``."""
    for nombre, texto in NOTAS_CAMPOS.items():
        if nombre in form.fields:
            form.fields[nombre].help_text = texto
    for nombre, texto in AYUDA_CAMPOS.items():
        if nombre in form.fields:
            form.fields[nombre].ayuda = texto


SI_NO = [("", "—"), ("si", "Sí"), ("no", "No")]
NIVEL_SNIES = {
    NivelFormacion.TECNICO: NivelEstudio.TECNICO,
    NivelFormacion.TECNOLOGO: NivelEstudio.TECNOLOGICO,
    NivelFormacion.PROFESIONAL: NivelEstudio.PREGRADO,
    NivelFormacion.POSGRADO: NivelEstudio.POSGRADO,
}


def _si_no(valor):
    return {"si": True, "no": False}.get(valor)


def _telefono(valor: str) -> str:
    digitos = re.sub(r"\D", "", valor or "")
    if digitos and not 7 <= len(digitos) <= 10:
        raise forms.ValidationError("Escriba un número de 7 a 10 dígitos")
    return digitos


class PromedioField(forms.DecimalField):
    """Promedio de 0 a 5 con máximo dos decimales. Acepta coma o punto y lo muestra con coma."""

    def __init__(self, **kwargs):
        super().__init__(
            min_value=0,
            max_value=5,
            max_digits=3,
            decimal_places=2,
            widget=forms.TextInput(
                attrs={
                    "inputmode": "decimal",
                    "autocomplete": "off",
                    "placeholder": "Ej.: 4,2",
                }
            ),
            **kwargs,
        )

    def clean(self, value):
        try:
            return super().clean(str(value or "").strip().replace(",", "."))
        except forms.ValidationError as error:
            raise forms.ValidationError(MENSAJE_PROMEDIO_INVALIDO) from error

    def prepare_value(self, value):
        return value if value is None else str(value).replace(".", ",")


class SolicitudForm(forms.ModelForm):
    trabaja = forms.TypedChoiceField(
        label="¿Trabaja actualmente?",
        choices=SI_NO,
        coerce=_si_no,
        required=False,
        empty_value=None,
    )
    grupos_poblacionales = forms.MultipleChoiceField(
        label="¿Pertenece a alguno de estos grupos?",
        choices=GrupoPoblacional.choices,
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )
    eps = forms.ChoiceField(
        label="EPS",
        choices=[("", "Elija su EPS"), *Eps.choices],
        required=False,
    )
    otros_apoyos = forms.MultipleChoiceField(
        label="¿Recibe alguno de estos subsidios, incentivos o apoyos?",
        choices=OtroApoyo.choices,
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )
    dias_clase = forms.MultipleChoiceField(
        label="Días que asiste a clases",
        choices=DiaSemana.choices,
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )

    promedio_once = PromedioField(label="Promedio de grado once", required=False)
    municipio_destino = forms.CharField(
        label="Destino (ciudad o municipio)",
        required=False,
        widget=forms.TextInput(attrs={"list": "municipios", "autocomplete": "off"}),
    )

    class Meta:
        model = FormularioSolicitud
        fields = [
            c.name
            for c in FormularioSolicitud._meta.fields
            if c.editable
            and c.name not in ("id", "postulacion", "declaraciones", "destino", "ciudad_destino")
        ]
        widgets = {
            "sisben_fecha_encuesta": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "fecha_grado": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "emergencia_telefono": forms.TextInput(attrs={"inputmode": "tel"}),
            "nequi": forms.TextInput(attrs={"inputmode": "tel"}),
            "valor_matricula": forms.NumberInput(attrs={"inputmode": "numeric", "step": "1"}),
        }
        labels = {"autoriza_datos_sensibles": ""}

    def __init__(self, *args, periodo: str = "", campos: list[str] | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        # Cada fase del portal edita solo sus campos; los demás quedan como estaban.
        if campos is not None:
            for nombre in list(self.fields):
                if nombre not in campos:
                    del self.fields[nombre]
        for campo in self.fields.values():
            campo.required = False
        # Una EPS escrita a mano antes de tener la lista se conserva como opción para no perderla.
        actual = self.instance.eps if self.instance.pk else ""
        if "eps" in self.fields and actual:
            opciones = self.fields["eps"].choices
            if actual not in {valor for valor, _ in opciones}:
                self.fields["eps"].choices = [*opciones, (actual, actual)]
        if self.instance.pk:
            self.initial["trabaja"] = {True: "si", False: "no"}.get(self.instance.trabaja, "")
        self.municipios = []
        if "municipio_destino" in self.fields:
            self.municipios = list(Municipio.objects.all())
            if self.instance.ciudad_destino_id:
                self.initial["municipio_destino"] = str(self.instance.ciudad_destino)
        if "autoriza_datos_sensibles" in self.fields:
            self.fields["autoriza_datos_sensibles"].label = AUTORIZACION_DATOS_SENSIBLES
        _poner_notas(self)

    def clean_otros_apoyos(self):
        apoyos = self.cleaned_data.get("otros_apoyos") or []
        if "ninguno" in apoyos and len(apoyos) > 1:
            raise forms.ValidationError(MENSAJE_NINGUNO_CON_OTRO)
        return apoyos

    def clean_emergencia_telefono(self):
        return _telefono(self.cleaned_data["emergencia_telefono"])

    def clean_municipio_destino(self):
        texto = normalizar(self.cleaned_data["municipio_destino"])
        if not texto:
            self.instance.ciudad_destino = None
            return ""
        exactos = [m for m in self.municipios if normalizar(str(m)) == texto]
        por_nombre = [m for m in self.municipios if normalizar(m.nombre) == texto]
        candidatos = exactos or por_nombre
        if len(candidatos) != 1:
            raise forms.ValidationError(
                "Elija el municipio de la lista (si hay varios con el mismo nombre, "
                "el que tenga su departamento)."
            )
        self.instance.ciudad_destino = candidatos[0]
        return str(candidatos[0])

    def clean_nequi(self):
        return _telefono(self.cleaned_data["nequi"])

    def clean_sisben_categoria(self):
        valor = re.sub(r"\s+", "", self.cleaned_data["sisben_categoria"] or "").upper()
        if not valor:
            return ""
        grupo = re.fullmatch(r"([A-D])(\d{1,2})", valor)
        if not grupo or not GrupoSisben.es_valido(grupo[1], int(grupo[2])):
            raise forms.ValidationError(MENSAJE_SISBEN_INVALIDO)
        return f"{grupo[1]}{int(grupo[2])}"

    def clean(self):
        datos = super().clean()
        # Sin EPS no hay tipo de afiliación.
        if datos.get("eps") == Eps.NINGUNA:
            datos["afiliacion_eps"] = ""
        if "grupos_poblacionales" not in self.fields:
            if datos.get("trabaja") is False:
                datos.update(sector_laboral="", empresa="", cargo="")
            return datos
        grupos = datos.get("grupos_poblacionales") or []
        unicas = {GrupoPoblacional.NINGUNO, GrupoPoblacional.NO_RESPONDE} & set(grupos)
        if unicas and len(grupos) > 1:
            self.add_error("grupos_poblacionales", MENSAJE_GRUPO_UNICO)
        if GrupoPoblacional.sensibles(grupos) and not datos.get("autoriza_datos_sensibles"):
            self.add_error(
                "autoriza_datos_sensibles",
                "Para registrar el grupo poblacional marque la autorización, o deje el grupo "
                "sin marcar",
            )
        if not GrupoPoblacional.sensibles(grupos):
            datos["autoriza_datos_sensibles"] = False
            datos["grupo_otro"] = ""
        if datos.get("trabaja") is False:
            datos.update(sector_laboral="", empresa="", cargo="")
        return datos


class ProgramaForm(forms.ModelForm):
    programa = forms.ModelChoiceField(
        queryset=Programa.objects.filter(activo=True), required=False, widget=forms.HiddenInput
    )
    continua_mismo_programa = forms.TypedChoiceField(
        label="¿Continúa con el mismo programa e institución del semestre anterior?",
        choices=SI_NO,
        coerce=_si_no,
        required=False,
        empty_value=None,
    )

    class Meta:
        model = DatosAcademicos
        fields = [
            "programa",
            "institucion_texto",
            "programa_texto",
            "ciudad",
            "sede",
            "nivel",
            "modalidad",
            "horario",
            "snies",
            "semestre",
            "continua_mismo_programa",
            "promedio",
            "materias_inscritas",
            "materias_aprobadas",
            "materias_perdidas",
        ]
        labels = {
            "institucion_texto": "Institución de educación superior",
            "programa_texto": "Programa (carrera)",
            "semestre": "Semestre que ingresa",
            "promedio": "Promedio del semestre anterior (0 a 5)",
            "materias_inscritas": "N.º de materias inscritas",
            "materias_aprobadas": "Aprobadas",
            "materias_perdidas": "Perdidas",
        }
        widgets = {
            "promedio": forms.NumberInput(attrs={"step": "0.01", "inputmode": "decimal"}),
            "snies": forms.TextInput(attrs={"readonly": True, "tabindex": "-1"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            valor = self.instance.continua_mismo_programa
            self.initial["continua_mismo_programa"] = {True: "si", False: "no"}.get(valor, "")
        _poner_notas(self)
        for nombre, lista in (
            ("institucion_texto", "resultados-institucion"),
            ("programa_texto", "resultados-programa"),
        ):
            self.fields[nombre].widget.attrs.update(
                {"autocomplete": "off", "aria-controls": lista, "aria-autocomplete": "list"}
            )

    def clean(self):
        datos = super().clean()
        # Institución y programa solo del catálogo SNIES: el texto se copia del registro.
        programa = datos.get("programa")
        if programa:
            datos["institucion_texto"] = programa.institucion.nombre_oficial[:200]
            datos["programa_texto"] = programa.nombre[:200]
            datos["snies"] = programa.snies
        else:
            if datos.get("programa_texto"):
                self.add_error("programa_texto", "Elija el programa de la lista del SNIES.")
            datos["snies"] = ""
        inscritas = datos.get("materias_inscritas")
        for campo in ("materias_aprobadas", "materias_perdidas"):
            valor = datos.get(campo)
            if inscritas is not None and valor is not None and valor > inscritas:
                self.add_error(campo, "No puede ser mayor que las inscritas")
        return datos


class BeneficiosForm(forms.Form):
    modalidad = forms.ChoiceField(
        label="Incentivo especial o línea de formación (elija una)",
        choices=[("", "Ninguno")] + list(ModalidadBeneficio.choices),
        widget=forms.RadioSelect,
        required=False,
    )
    otros = forms.MultipleChoiceField(
        label="Otros subsidios y apoyos",
        choices=OTROS_SUBSIDIOS,
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )

    def clean(self):
        datos = super().clean()
        elegidos = (1 if datos.get("modalidad") else 0) + len(datos.get("otros") or [])
        if elegidos > MAXIMO_BENEFICIOS:
            raise forms.ValidationError(MENSAJE_MAXIMO)
        return datos

    def _opciones(self, campo: str) -> list[dict]:
        """Cada opción del campo con su texto de ayuda, para pintarla con el "?"."""
        return [
            {"opcion": opcion, "ayuda": AYUDA_BENEFICIOS.get(opcion.data["value"], "")}
            for opcion in self[campo]
        ]

    @property
    def modalidad_opciones(self) -> list[dict]:
        return self._opciones("modalidad")

    @property
    def otros_opciones(self) -> list[dict]:
        return self._opciones("otros")


class DeclaracionesForm(forms.Form):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for i, texto in enumerate(DECLARACIONES, start=1):
            self.fields[f"d{i}"] = forms.BooleanField(label=f"{i}. {texto}", required=False)

    def como_lista(self) -> list[bool]:
        return [bool(self.cleaned_data.get(f"d{i}")) for i in range(1, len(DECLARACIONES) + 1)]
