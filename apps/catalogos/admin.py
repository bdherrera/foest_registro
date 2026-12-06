from django.contrib import admin

from .models import DestinoTransporte, Institucion, ParametroAnual, Programa


@admin.register(Institucion)
class InstitucionAdmin(admin.ModelAdmin):
    search_fields = ("nombre_oficial", "nit")


@admin.register(Programa)
class ProgramaAdmin(admin.ModelAdmin):
    list_display = ("nombre", "institucion", "nivel", "snies")
    list_filter = ("nivel",)
    search_fields = ("nombre", "snies")
    autocomplete_fields = ("institucion",)


@admin.register(DestinoTransporte)
class DestinoTransporteAdmin(admin.ModelAdmin):
    list_display = ("nombre", "valor_recorrido", "vigente_desde")


@admin.register(ParametroAnual)
class ParametroAnualAdmin(admin.ModelAdmin):
    list_display = ("anio", "smmlv")
