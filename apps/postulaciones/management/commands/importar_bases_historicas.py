"""Carga las bases históricas de FOEST (Excel) en la base de datos.

Uso:
    python manage.py importar_bases_historicas "BASE 2025-1.xlsx" "BASE 2025-2.xlsx"
    python manage.py importar_bases_historicas carpeta/*.xlsx --simular
    python manage.py importar_bases_historicas archivo.xlsx --periodo 2026-1

Se puede repetir sin duplicar: actualiza lo importado antes. Nunca toca las postulaciones hechas
en la plataforma ni los datos de personas que ya tienen cuenta. Los archivos con contraseña se
informan y se saltan.
"""

from __future__ import annotations

import datetime
from collections import Counter
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.convocatorias.models import Convocatoria, EstadoConvocatoria, Regimen, TipoBeneficio
from apps.nucleo.models import Contacto, Persona
from apps.postulaciones.importador import (
    ArchivoIlegible,
    RegistroHistorico,
    leer_libro,
    periodo_desde_nombre,
)
from apps.postulaciones.models import (
    BeneficioSolicitado,
    DatosAcademicos,
    EstadoPostulacion,
    Postulacion,
    ResultadoBeneficio,
)

P = EstadoPostulacion
REGIMENES = {
    "012/2016": ("Acuerdo 012 de 2016", "2016-1"),
    "02/2023": ("Acuerdo 02 de 2023", "2024-1"),
    "023/2025": ("Acuerdo 023 de 2025", "2026-1"),
}


class Simulacion(Exception):
    """Deshace la transacción al simular."""


def codigo_regimen(normatividad: str, periodo: str) -> str:
    """Por el número del acuerdo si la fila lo trae; si no, por el periodo.

    Las etiquetas NUEVO/ANTIGUO cambian de sentido entre años, por eso no se usan.
    """
    n = normatividad.upper()
    if "2025" in n:
        return "023/2025"
    if "2023" in n:
        return "02/2023"
    if "2016" in n:
        return "012/2016"
    if periodo < "2024-1":
        return "012/2016"
    if periodo < "2026-1":
        return "02/2023"
    return "023/2025"


def fechas_convocatoria(periodo: str) -> tuple[datetime.date, datetime.date]:
    """Fechas aproximadas: el primer semestre se convoca a fin del año anterior."""
    anio, semestre = int(periodo[:4]), periodo[-1]
    if semestre == "1":
        return datetime.date(anio - 1, 11, 1), datetime.date(anio, 3, 31)
    return datetime.date(anio, 5, 1), datetime.date(anio, 8, 31)


def resultado_beneficio(estado: str | None) -> str:
    if estado == P.CUMPLE:
        return ResultadoBeneficio.APROBADO
    if estado in (P.NO_CUMPLE, P.RENUNCIA, P.EXTEMPORANEA):
        return ResultadoBeneficio.NO_APROBADO
    return ResultadoBeneficio.PENDIENTE


class Command(BaseCommand):
    help = "Importa las bases históricas de FOEST (Excel 2018-2026)."

    def add_arguments(self, parser):
        parser.add_argument("archivos", nargs="+", help="Archivos .xlsx")
        parser.add_argument(
            "--periodo", help="Periodo (ej. 2026-1) si no se deduce del nombre del archivo"
        )
        parser.add_argument(
            "--simular", action="store_true", help="Lee y cuenta todo, pero no guarda nada"
        )

    def handle(self, *args, **opciones):
        if opciones["periodo"] and len(opciones["archivos"]) > 1:
            raise CommandError("--periodo solo se usa con un archivo")
        total = Counter()
        for nombre in opciones["archivos"]:
            ruta = Path(nombre)
            periodo = opciones["periodo"] or periodo_desde_nombre(ruta.name)
            if not periodo:
                self.stdout.write(self.style.WARNING(f"{ruta.name}: no se deduce el periodo"))
                total["archivos_saltados"] += 1
                continue
            try:
                hoja, _, _, registros = leer_libro(ruta)
            except (ArchivoIlegible, FileNotFoundError) as error:
                self.stdout.write(self.style.WARNING(f"{ruta.name}: se salta ({error})"))
                total["archivos_saltados"] += 1
                continue
            try:
                with transaction.atomic():
                    cuenta = self._importar(periodo, registros)
                    if opciones["simular"]:
                        raise Simulacion
            except Simulacion:
                pass
            total.update(cuenta)
            total["archivos"] += 1
            self.stdout.write(
                f"{ruta.name} [{periodo}, hoja '{hoja}']: "
                + ", ".join(f"{k} {v}" for k, v in sorted(cuenta.items()))
            )
        prefijo = "SIMULACIÓN, no se guardó nada. " if opciones["simular"] else ""
        self.stdout.write(
            self.style.SUCCESS(
                prefijo + "Total: " + ", ".join(f"{k} {v}" for k, v in sorted(total.items()))
            )
        )

    # --- Guardado ----------------------------------------------------------------------------

    def _importar(self, periodo: str, registros: list[RegistroHistorico]) -> Counter:
        cuenta = Counter(filas=len(registros))
        inicio, fin = fechas_convocatoria(periodo)
        convocatoria, _ = Convocatoria.objects.get_or_create(
            periodo=periodo,
            defaults={
                "fecha_apertura": inicio,
                "fecha_cierre": fin,
                "estado": EstadoConvocatoria.CERRADA,
            },
        )
        regimenes: dict[str, Regimen] = {}
        for registro in registros:
            codigo = codigo_regimen(registro.normatividad, periodo)
            if codigo not in regimenes:
                nombre, desde = REGIMENES[codigo]
                regimenes[codigo], _ = Regimen.objects.get_or_create(
                    codigo=codigo, defaults={"nombre": nombre, "vigente_desde": desde}
                )
            persona, creada = self._persona(registro)
            cuenta["personas_nuevas" if creada else "personas_existentes"] += 1
            if self._contacto(persona, registro):
                cuenta["contactos_nuevos"] += 1
            resultado = self._postulacion(persona, convocatoria, regimenes[codigo], registro)
            cuenta[resultado] += 1
            if registro.estado is None:
                cuenta["sin_resultado_reconocido"] += 1
            if not registro.correo_1:
                cuenta["sin_correo_valido"] += 1
        return cuenta

    def _persona(self, r: RegistroHistorico) -> tuple[Persona, bool]:
        # La llave es el número: una TI que pasa a CC conserva el número.
        persona = Persona.objects.filter(numero_documento=r.numero_documento).first()
        if persona is None:
            persona = Persona.objects.create(
                tipo_documento=r.tipo_documento,
                numero_documento=r.numero_documento,
                nombres=r.nombres,
                apellidos=r.apellidos,
                fecha_nacimiento=r.fecha_nacimiento,
                genero=r.genero,
            )
            return persona, True
        if persona.usuario_id is None:
            cambios = []
            if not persona.fecha_nacimiento and r.fecha_nacimiento:
                persona.fecha_nacimiento = r.fecha_nacimiento
                cambios.append("fecha_nacimiento")
            if not persona.genero and r.genero:
                persona.genero = r.genero
                cambios.append("genero")
            if cambios:
                persona.save(update_fields=[*cambios, "actualizado_en"])
        return persona, False

    def _contacto(self, persona: Persona, r: RegistroHistorico) -> bool:
        if not r.correo_1 or persona.contactos.filter(correo_1__iexact=r.correo_1).exists():
            return False
        Contacto.objects.create(
            persona=persona,
            correo_1=r.correo_1,
            correo_2=r.correo_2,
            celular_1=r.celular_1,
            celular_2=r.celular_2,
            direccion=r.direccion,
            sector=r.sector,
        )
        return True

    def _postulacion(
        self, persona: Persona, convocatoria: Convocatoria, regimen: Regimen, r: RegistroHistorico
    ) -> str:
        existentes = Postulacion.objects.filter(persona=persona, convocatoria=convocatoria)
        if existentes.filter(importada=False).exists():
            return "ya_en_la_plataforma"
        # Sin resultado reconocido queda "Presentada": no cuenta como beneficio ni para
        # renovación, y la bandeja del gestor no muestra postulaciones importadas.
        estado = r.estado or P.PRESENTADA
        postulacion = existentes.filter(importada=True).first()
        if postulacion and postulacion.estado == P.CUMPLE and estado != P.CUMPLE:
            return "fila_repetida"  # otra fila de la misma persona ya la dejó aprobada
        datos = {
            "tramite": r.tramite,
            "regimen": regimen,
            "estado": estado,
            "numero_radicado": r.numero_radicado,
            "fecha_radicado": r.fecha_radicado if r.numero_radicado else None,
            "numero_carpeta": r.numero_carpeta,
            "nota_beneficiario": f"Importada. Resultado en la base: {r.resultado_texto}"[:1000],
        }
        if postulacion is None:
            postulacion = Postulacion.objects.create(
                persona=persona, convocatoria=convocatoria, importada=True, **datos
            )
            nueva = True
        else:
            Postulacion.objects.filter(pk=postulacion.pk).update(**datos)
            nueva = False
        self._beneficios(postulacion, r)
        if r.semestre:
            programa = " · ".join(x for x in (r.programa, r.institucion) if x)
            DatosAcademicos.objects.update_or_create(
                postulacion=postulacion,
                defaults={
                    "programa_texto": programa[:200],
                    "semestre": r.semestre,
                    "promedio": r.promedio,
                    "materias_inscritas": r.materias,
                },
            )
        return "postulaciones_nuevas" if nueva else "postulaciones_actualizadas"

    def _beneficios(self, postulacion: Postulacion, r: RegistroHistorico) -> None:
        postulacion.beneficios.all().delete()
        nuevos = []
        for tipo in r.beneficios:
            es_matricula = tipo in (TipoBeneficio.MATRICULA, TipoBeneficio.INCENTIVO)
            nuevos.append(
                BeneficioSolicitado(
                    postulacion=postulacion,
                    tipo=tipo,
                    porcentaje=r.porcentaje if es_matricula else None,
                    valor_base=r.valor_matricula if es_matricula else None,
                    valor_aprobado=r.valor_aprobado if es_matricula else r.valor_subsidio,
                    resultado=resultado_beneficio(r.resultado_por_beneficio.get(tipo)),
                )
            )
        BeneficioSolicitado.objects.bulk_create(nuevos)
