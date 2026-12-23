# Plazo de subsanación: 15 días hábiles (antes 9).

from django.db import migrations, models


def a_quince_dias(apps, schema_editor):
    """Las convocatorias que tenían el valor anterior por defecto (9) pasan a 15 días hábiles."""
    Convocatoria = apps.get_model("convocatorias", "Convocatoria")
    Convocatoria.objects.filter(dias_subsanacion=9).update(dias_subsanacion=15)


class Migration(migrations.Migration):

    dependencies = [
        ("convocatorias", "0004_subsanacion_nueve_dias"),
    ]

    operations = [
        migrations.AlterField(
            model_name="convocatoria",
            name="dias_subsanacion",
            field=models.PositiveSmallIntegerField(
                default=15, help_text="Días hábiles para corregir un documento observado"
            ),
        ),
        migrations.RunPython(a_quince_dias, migrations.RunPython.noop),
    ]
