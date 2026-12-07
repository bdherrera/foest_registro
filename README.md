# FOEST

Plataforma del Fondo para la Educación Superior de Tocancipá. El primer módulo permite que el beneficiario cargue sus documentos y que el personal FOEST los valide. La base de datos es la fuente de verdad, y el Excel de cada periodo se genera como exportación.

Diseño y fases: [docs/diseno.md](docs/diseno.md). Reglas para desarrollar: [docs/reglas-desarrollo.md](docs/reglas-desarrollo.md).

## Requisitos

- Docker Desktop
- Git
- Python 3.12 o superior (solo si se quiere correr las pruebas fuera de Docker)

## Primer arranque

```bash
cp .env.example .env          # en Windows: copy .env.example .env
docker compose up --build
docker compose exec web python manage.py createsuperuser
```

- Aplicación: http://localhost:8000
- Administración: http://localhost:8000/admin
- Chequeo de salud: http://localhost:8000/salud/
- Consola de MinIO (archivos): http://localhost:9001

## Pruebas y calidad

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows (en Linux/Mac: source .venv/bin/activate)
pip install -r requirements/dev.txt
pre-commit install
pytest
ruff check . && ruff format --check .
```

Sin `DATABASE_URL`, las pruebas usan SQLite en memoria. En la integración continua corren contra PostgreSQL.

## Estructura

| Carpeta | Contenido |
| --- | --- |
| `config/` | Configuración de Django por entorno (`dev`, `test`, `prod`) y Celery |
| `apps/nucleo/` | Usuarios, personas, ingreso por código, motor de estados y auditoría |
| `apps/catalogos/` | Instituciones y programas |
| `apps/convocatorias/` | Convocatorias, cortes, regímenes y matriz de requisitos (fase 1) |
| `apps/postulaciones/` | Solicitudes, cargue y validación de documentos (fases 1, 3 y 4) |
| `apps/reportes/` | Importación y exportación de las bases Excel (fase 2) |
| `tests/` | Pruebas automáticas |

## Datos reales

Las bases Excel, la hoja SISBÉN y los documentos de los beneficiarios **nunca** se suben a este repositorio. Van en una carpeta `datos/` local, que está excluida por `.gitignore` y bloqueada por pre-commit.

### Importar las bases históricas

Copie los Excel en `datos/` y ejecute (primero con `--simular` para ver los conteos sin guardar):

```bash
docker compose exec web python manage.py importar_bases_historicas datos/*.xlsx --simular
docker compose exec web python manage.py importar_bases_historicas datos/*.xlsx
# Un archivo cuyo nombre no trae el periodo:
docker compose exec web python manage.py importar_bases_historicas "datos/BASE OFICIAL.xlsx" --periodo 2026-1
```

- Se puede repetir sin duplicar. No modifica postulaciones hechas en la plataforma ni datos de personas que ya tienen cuenta.
- Nunca lee las hojas SISBÉN. Los archivos con contraseña se informan y se saltan.
- Las postulaciones importadas no aparecen en la bandeja del gestor, pero sí cuentan para proponer Renovación o Reintegro, y el correo de la base permite entrar con el botón "Sí, soy yo".
- Si hay dos versiones del mismo periodo, importe solo la definitiva.

### Correos de aviso y plazos de subsanación

El estudiante recibe un correo al enviar su postulación, cuando debe corregir documentos, dos días hábiles antes de que venza su plazo, al recibir sus correcciones y con la decisión final. Los envía el `worker` (Celery). Cada mañana (6:15) el `worker --beat` cierra como No cumple las subsanaciones vencidas; sin Celery beat se puede programar `python manage.py procesar_subsanaciones` en el cron del servidor. Configure `EMAIL_URL`, `DEFAULT_FROM_EMAIL` y `SITIO_URL` (dirección pública, para los enlaces).
