"""Carga los municipios de Colombia desde apps/catalogos/datos/municipios.json."""

import json
from pathlib import Path

from django.db import migrations

ARCHIVO = Path(__file__).resolve().parent.parent / "datos" / "municipios.json"


def cargar(apps, schema_editor):
    Municipio = apps.get_model("catalogos", "Municipio")
    filas = json.loads(ARCHIVO.read_text(encoding="utf-8"))
    existentes = set(Municipio.objects.values_list("departamento", "nombre"))
    Municipio.objects.bulk_create(
        [
            Municipio(departamento=departamento, nombre=nombre)
            for departamento, nombre in filas
            if (departamento, nombre) not in existentes
        ]
    )


class Migration(migrations.Migration):
    dependencies = [("catalogos", "0005_municipios")]

    operations = [migrations.RunPython(cargar, migrations.RunPython.noop)]
