from django.contrib import admin

from .models import Convocatoria, Corte, Regimen, ReglaCalculo, Requisito, TipoDocumento


class CorteEnLinea(admin.TabularInline):
    model = Corte
    extra = 0


@admin.register(Convocatoria)
class ConvocatoriaAdmin(admin.ModelAdmin):
    list_display = ("periodo", "estado", "fecha_apertura", "fecha_cierre")
    inlines = [CorteEnLinea]


@admin.register(Regimen)
class RegimenAdmin(admin.ModelAdmin):
    list_display = ("codigo", "nombre", "vigente_desde", "amparado_en_reintegro")


@admin.register(TipoDocumento)
class TipoDocumentoAdmin(admin.ModelAdmin):
    list_display = ("nombre", "codigo", "permanente", "es_identidad", "vigencia_meses")
    search_fields = ("nombre", "codigo")


@admin.register(Requisito)
class RequisitoAdmin(admin.ModelAdmin):
    list_display = ("regimen", "tramite", "beneficio", "tipo_documento", "obligatorio")
    list_filter = ("regimen", "tramite", "beneficio")


@admin.register(ReglaCalculo)
class ReglaCalculoAdmin(admin.ModelAdmin):
    list_display = ("regimen", "beneficio", "linea", "modo", "porcentaje_fijo", "tope_smmlv")
    list_filter = ("regimen", "beneficio", "modo")
