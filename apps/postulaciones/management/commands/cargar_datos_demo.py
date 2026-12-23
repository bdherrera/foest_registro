"""Carga datos ficticios para probar la plataforma en un entorno local.

Uso: python manage.py cargar_datos_demo
Nunca se ejecuta con DEBUG apagado. Los valores (SMMLV, tarifas, porcentajes) son de ejemplo.
"""

import datetime
import io
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageDraw

from apps.catalogos.models import (
    DestinoTransporte,
    Institucion,
    Municipio,
    ParametroAnual,
    Programa,
)
from apps.convocatorias.models import (
    Convocatoria,
    EstadoConvocatoria,
    ModoCalculo,
    Regimen,
    ReglaCalculo,
    Requisito,
    TipoDocumento,
    Tramite,
)
from apps.nucleo import roles
from apps.nucleo.models import Contacto, Persona, Usuario
from apps.postulaciones import formulario as formulario_ge
from apps.postulaciones import servicios
from apps.postulaciones.estados import maquina_postulacion
from apps.postulaciones.models import (
    DatosAcademicos,
    EstadoDocumento,
    EstadoPostulacion,
    FormularioSolicitud,
)
from apps.postulaciones.textos import DECLARACIONES

CLAVE_DEMO = "foest-demo-2026"

TIPOS = {
    "formulario": ("Formulario firmado (escaneado)", {}),
    "foto": ("Foto 3x4", {}),
    "cedula": ("Documento de identidad", {"es_identidad": True}),
    "diploma": ("Diploma de bachiller", {"permanente": True}),
    "icfes": ("Resultado ICFES", {"permanente": True}),
    "matricula": ("Recibo de matrícula", {}),
    "pagare": ("Pagaré", {}),
    "sisben": ("Certificado SISBÉN", {"vigencia_meses": 12}),
    "cuenta": ("Certificado bancario", {}),
}


def _pdf(texto: str) -> bytes:
    """PDF mínimo de una página con una línea de texto."""
    contenido = f"BT /F1 20 Tf 40 120 Td ({texto}) Tj ET".encode("latin-1")
    objetos = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 420 260]/Contents 4 0 R"
        b"/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length " + str(len(contenido)).encode() + b">>stream\n" + contenido + b"\nendstream",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>",
    ]
    salida = bytearray(b"%PDF-1.4\n")
    posiciones = []
    for numero, cuerpo in enumerate(objetos, start=1):
        posiciones.append(len(salida))
        salida += f"{numero} 0 obj\n".encode() + cuerpo + b"\nendobj\n"
    inicio_xref = len(salida)
    salida += f"xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n".encode()
    for posicion in posiciones:
        salida += f"{posicion:010d} 00000 n \n".encode()
    salida += (
        f"trailer<</Size {len(objetos) + 1}/Root 1 0 R>>\nstartxref\n{inicio_xref}\n%%EOF".encode()
    )
    return bytes(salida)


def _foto_demo() -> bytes:
    """Silueta dibujada en 3x4: nunca la cara de una persona real."""
    imagen = Image.new("RGB", (600, 800), "#dfe6fb")
    dibujo = ImageDraw.Draw(imagen)
    dibujo.ellipse((190, 170, 410, 460), fill="#5b6485")
    dibujo.ellipse((80, 500, 520, 1100), fill="#5b6485")
    salida = io.BytesIO()
    imagen.save(salida, "JPEG", quality=88)
    return salida.getvalue()


def _usuario(correo: str, rol: str, clave: str | None = None) -> Usuario:
    usuario, _ = Usuario.objects.get_or_create(email=correo)
    if clave:
        usuario.set_password(clave)
    else:
        usuario.set_unusable_password()
    usuario.correo_verificado = True
    usuario.save()
    usuario.groups.add(Group.objects.get(name=rol))
    return usuario


class Command(BaseCommand):
    help = "Carga datos ficticios para probar localmente (solo con DEBUG activo)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--nueva-version",
            action="store_true",
            help="Simula que la estudiante corrige su recibo de matrícula observado",
        )

    @transaction.atomic
    def handle(self, *args, **opciones):
        if not settings.DEBUG:
            raise CommandError("Solo se permite con DEBUG=True (entorno local).")
        if opciones["nueva_version"]:
            self._nueva_version()
            return
        hoy = timezone.localdate()
        periodo = f"{hoy.year}-{1 if hoy.month <= 6 else 2}"

        regimen, _ = Regimen.objects.get_or_create(
            codigo="023/2025", defaults={"nombre": "Acuerdo 023 de 2025", "vigente_desde": "2026-1"}
        )
        convocatoria, _ = Convocatoria.objects.update_or_create(
            periodo=periodo,
            defaults={
                "fecha_apertura": hoy - datetime.timedelta(days=15),
                "fecha_cierre": hoy + datetime.timedelta(days=30),
                "estado": EstadoConvocatoria.ABIERTA,
            },
        )
        tipos = {}
        for codigo, (nombre, extra) in TIPOS.items():
            tipos[codigo], _ = TipoDocumento.objects.get_or_create(
                codigo=codigo, defaults={"nombre": nombre, **extra}
            )
        for tramite in Tramite.values:
            for codigo in TIPOS:
                beneficio = "transporte" if codigo == "cuenta" else ""
                Requisito.objects.get_or_create(
                    regimen=regimen,
                    tramite=tramite,
                    beneficio=beneficio,
                    tipo_documento=tipos[codigo],
                )

        ParametroAnual.objects.get_or_create(
            anio=int(periodo[:4]), defaults={"smmlv": Decimal("1500000")}
        )
        DestinoTransporte.objects.get_or_create(
            nombre="Bogotá", vigente_desde="2026-1", defaults={"valor_recorrido": Decimal("7000")}
        )
        DestinoTransporte.objects.get_or_create(
            nombre="Zipaquirá",
            vigente_desde="2026-1",
            defaults={"valor_recorrido": Decimal("4500")},
        )
        reglas = [
            {"linea": "Línea 1, convenio", "porcentaje_fijo": 100},
            {
                "linea": "Línea 2, pacto entre tres",
                "usa_porcentaje_ies": True,
                "porcentaje_minimo": 20,
                "porcentaje_maximo": 30,
            },
            {
                "linea": "Línea 3, pacto entre cuatro",
                "usa_porcentaje_ies": True,
                "porcentaje_maximo": 25,
            },
            {
                "linea": "Línea 4, pacto especial",
                "porcentaje_maximo": 30,
                "matricula_maxima_smmlv": 6,
            },
            {
                "linea": "Línea 5, pacto diferencial",
                "porcentaje_fijo": 30,
                "matricula_maxima_smmlv": 6,
            },
        ]
        for regla in reglas:
            linea = regla.pop("linea")
            ReglaCalculo.objects.get_or_create(
                regimen=regimen,
                beneficio="matricula",
                linea=linea,
                defaults={"modo": ModoCalculo.PORCENTAJE_MATRICULA, **regla},
            )
        ReglaCalculo.objects.get_or_create(
            regimen=regimen,
            beneficio="transporte",
            linea="",
            defaults={"modo": ModoCalculo.RECORRIDOS, "semanas": 16},
        )

        revisor = _usuario("revisor@foest.local", roles.REVISOR, CLAVE_DEMO)
        _usuario("coordinador@foest.local", roles.COORDINADOR, CLAVE_DEMO)
        estudiante = _usuario("estudiante@foest.local", roles.BENEFICIARIO)
        persona, _ = Persona.objects.get_or_create(
            tipo_documento="CC",
            numero_documento="1000000001",
            defaults={
                "nombres": "Laura",
                "apellidos": "Demo Ficticia",
                "fecha_nacimiento": datetime.date(2004, 5, 10),
                "fecha_expedicion": datetime.date(2022, 5, 20),
                "usuario": estudiante,
            },
        )

        postulacion = servicios.crear_postulacion(
            persona, convocatoria, ["matricula", "transporte"]
        )
        if not persona.contactos.exists():
            Contacto.objects.create(
                persona=persona,
                correo_1=estudiante.email,
                celular_1="3000000001",
                direccion="Calle ficticia 1 # 2-3",
                sector="Centro",
            )
        institucion, _ = Institucion.objects.get_or_create(nombre_oficial="UNIVERSIDAD DEMO")
        programa, _ = Programa.objects.get_or_create(
            snies="999999",
            defaults={
                "institucion": institucion,
                "nombre": "ENFERMERIA",
                "nivel": "profesional",
                "modalidad": "Presencial",
                "municipio": "Bogotá",
                "busqueda": "ENFERMERIA UNIVERSIDAD DEMO BOGOTA 999999",
            },
        )
        DatosAcademicos.objects.get_or_create(
            postulacion=postulacion,
            defaults={
                "programa": programa,
                "institucion_texto": programa.institucion.nombre_oficial,
                "programa_texto": programa.nombre,
                "snies": programa.snies,
                "semestre": 3,
                "promedio": Decimal("4.10"),
                "ciudad": "Bogotá",
                "nivel": "pregrado",
                "modalidad": "presencial",
                "horario": "diurno",
            },
        )
        FormularioSolicitud.objects.get_or_create(
            postulacion=postulacion,
            defaults={
                "lugar_expedicion": "Tocancipá",
                "estado_civil": "soltero",
                "eps": "Salud Total EPS",
                "otros_apoyos": ["ninguno"],
                "grupos_poblacionales": ["ninguno"],
                "afiliacion_eps": "beneficiario",
                "trabaja": False,
                "vivienda": "familiar",
                "estrato": 2,
                "personas_hogar": 4,
                "emergencia_nombre": "Familiar Demo",
                "emergencia_telefono": "3000000009",
                "emergencia_parentesco": "Madre",
                "colegio": "Colegio Demo",
                "icfes_puntaje": 310,
                "icfes_anio": 2023,
                "valor_matricula": Decimal("2800000"),
                "dias_clase": ["lunes", "martes", "miercoles", "jueves"],
                "ciudad_destino": Municipio.objects.filter(nombre="Bogotá, D.C.").first(),
                "nequi": "3000000001",
                "declaraciones": [True] * len(DECLARACIONES),
            },
        )
        postulacion.beneficios.filter(tipo="matricula").update(modalidad="linea_2")
        formulario_ge.sincronizar_calculo(postulacion)
        if postulacion.estado == EstadoPostulacion.BORRADOR:
            for documento in postulacion.documentos.select_related("requisito__tipo_documento"):
                tipo = documento.requisito.tipo_documento
                if tipo.es_foto:
                    archivo = SimpleUploadedFile("foto-3x4.jpg", _foto_demo())
                else:
                    texto = tipo.nombre.encode("latin-1", "replace").decode("latin-1")
                    archivo = SimpleUploadedFile(
                        f"{tipo.codigo}.pdf", _pdf(f"{texto} - documento de prueba")
                    )
                servicios.cargar_archivo(documento, archivo, estudiante)
            maquina_postulacion.transicionar(postulacion, EstadoPostulacion.PRESENTADA, estudiante)
            maquina_postulacion.transicionar(postulacion, EstadoPostulacion.EN_REVISION, revisor)

        # Aspirante sin postulación: sirve para probar el cargue de documentos desde el portal.
        aspirante = _usuario("aspirante@foest.local", roles.BENEFICIARIO)
        Persona.objects.get_or_create(
            tipo_documento="CC",
            numero_documento="1000000002",
            defaults={
                "nombres": "Andrés",
                "apellidos": "Demo Ficticio",
                "fecha_nacimiento": datetime.date(2005, 8, 15),
                "fecha_expedicion": datetime.date(2023, 8, 20),
                "usuario": aspirante,
            },
        )

        # Persona de las bases históricas, con correo registrado y sin cuenta: al ingresar con
        # su documento y ese correo solo confirma con un botón, sin llenar el formulario de datos.
        registrada, creada = Persona.objects.get_or_create(
            tipo_documento="CC",
            numero_documento="1000000003",
            defaults={
                "nombres": "Camila",
                "apellidos": "Registrada Ficticia",
                "fecha_nacimiento": datetime.date(2003, 2, 11),
            },
        )
        if creada:
            Contacto.objects.create(
                persona=registrada,
                correo_1="registrada@foest.local",
                celular_1="3000000000",
                direccion="Dirección de prueba",
            )

        self.stdout.write(self.style.SUCCESS("Datos de prueba listos."))
        self.stdout.write(
            f"Gestor:   http://localhost:8000/gestor/  revisor@foest.local / {CLAVE_DEMO}"
        )
        self.stdout.write(
            "Portal:   http://localhost:8000/ingreso/  CC 1000000001 + estudiante@foest.local "
            "(código en los logs)"
        )
        self.stdout.write(
            "Cargue:   http://localhost:8000/ingreso/  CC 1000000002 + aspirante@foest.local "
            "(sin postulación aún)"
        )
        self.stdout.write(
            "Registro: http://localhost:8000/ingreso/  CC 1000000003 + registrada@foest.local "
            "(solo confirma)"
        )
        self.stdout.write("Administración: cree un superusuario con createsuperuser")

    def _nueva_version(self):
        persona = Persona.objects.filter(numero_documento="1000000001").first()
        postulacion = persona and persona.postulaciones.order_by("-creado_en").first()
        if postulacion is None:
            raise CommandError("Primero ejecute cargar_datos_demo sin opciones.")
        documento = postulacion.documentos.get(requisito__tipo_documento__codigo="matricula")
        if (
            documento.estado != EstadoDocumento.SUBSANABLE
            or postulacion.estado != EstadoPostulacion.SUBSANACION
        ):
            raise CommandError(
                "En el gestor marque el recibo de matrícula como Subsanable y pase la "
                "postulación a Subsanación; luego vuelva a ejecutar este comando."
            )
        version = documento.archivo.version + 1 if documento.archivo else 1
        archivo = SimpleUploadedFile(
            "matricula-corregida.pdf", _pdf(f"Recibo de matricula corregido - version {version}")
        )
        servicios.cargar_archivo(documento, archivo, persona.usuario)
        self.stdout.write(
            self.style.SUCCESS(
                "La estudiante subió una versión nueva. En el gestor aparecerá el aviso "
                "con el botón Actualizar en menos de 20 segundos."
            )
        )
