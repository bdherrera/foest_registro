from django.contrib import admin

from .models import Institucion, Programa


@admin.register(Institucion)
class InstitucionAdmin(admin.ModelAdmin):
    search_fields = ("nombre_oficial", "nit")


@admin.register(Programa)
class ProgramaAdmin(admin.ModelAdmin):
    list_display = ("nombre", "institucion", "nivel", "snies")
    list_filter = ("nivel",)
    search_fields = ("nombre", "snies")
    autocomplete_fields = ("institucion",)
