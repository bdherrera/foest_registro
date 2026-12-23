# FOEST

Plataforma del Fondo para la Educación Superior de Tocancipá. El beneficiario se postula en línea y carga sus soportes; el personal de FOEST los revisa, los valida o los observa, y calcula el valor de cada beneficio. La base de datos es la fuente de verdad, y el Excel de cada periodo se genera como exportación.

Diseño y fases: [docs/diseno.md](docs/diseno.md). Reglas para desarrollar: [docs/reglas-desarrollo.md](docs/reglas-desarrollo.md).

## Contenido

1. [Visión general](#visión-general)
2. [Arquitectura y conexiones](#arquitectura-y-conexiones)
3. [Variables de entorno](#variables-de-entorno)
4. [Primer arranque](#primer-arranque)
5. [Estructura del código](#estructura-del-código)
6. [Modelo de datos](#modelo-de-datos)
7. [Flujos principales](#flujos-principales)
8. [Seguridad](#seguridad)
9. [Tareas en segundo plano](#tareas-en-segundo-plano)
10. [Pruebas, calidad e integración continua](#pruebas-calidad-e-integración-continua)
11. [Ramas y flujo de trabajo](#ramas-y-flujo-de-trabajo)
12. [Datos reales e importación](#datos-reales-e-importación)
13. [Producción](#producción)
14. [Estado actual y pendientes](#estado-actual-y-pendientes)
15. [Problemas frecuentes](#problemas-frecuentes)

## Visión general

Hay dos tipos de usuario con dos puertas de entrada distintas:

| Quién | Entra por | Cómo se autentica | Qué hace |
| --- | --- | --- | --- |
| Beneficiario (estudiante) | `/ingreso/` → `/portal/` | Correo y código de 6 dígitos de un solo uso | Completa sus datos y el formulario de solicitud, carga soportes, envía la postulación, corrige lo observado |
| Personal FOEST (Revisor, Coordinador) | `/gestor/entrar/` → `/gestor/` | Correo y contraseña de Django | Bandeja de postulaciones, visor de soportes, valida u observa documentos, registra el radicado, calcula beneficios, decide, exporta a Excel, consulta los documentos que cumplieron |
| Administrador | `/admin/` | Correo y contraseña | Catálogos, convocatorias, regímenes, requisitos, reglas de cálculo |

Los roles son grupos de Django (`Beneficiario`, `Revisor FOEST`, `Coordinador FOEST`, `Administrador`), creados por la migración `nucleo/0002_crear_roles`. Las cuentas del personal **no** reciben códigos por correo: solo entran con contraseña.

Pila tecnológica: Python 3.12, Django 5.2 LTS, PostgreSQL 17, Redis 7, Celery 5, almacenamiento de objetos compatible con S3 (MinIO en local), ClamAV, Gunicorn y WhiteNoise. Interfaz con plantillas de Django (renderizado en el servidor, sin API REST ni front-end separado).

## Arquitectura y conexiones

Es un **monolito modular**: un solo proyecto Django con módulos en `apps/`. Se despliega en dos procesos con la misma imagen (`web` y `worker`) más los servicios de apoyo.

```mermaid
flowchart LR
    B[Beneficiario<br/>navegador] -->|HTTPS| WEB
    G[Personal FOEST<br/>navegador] -->|HTTPS| WEB
    subgraph APP[Aplicación Django - misma imagen]
        WEB[web<br/>gunicorn]
        WRK[worker<br/>celery worker + beat]
    end
    WEB -->|DATABASE_URL| PG[(PostgreSQL)]
    WRK -->|DATABASE_URL| PG
    WEB -->|REDIS_URL<br/>cola y caché| RD[(Redis)]
    WRK -->|REDIS_URL<br/>cola y programación| RD
    WEB -->|AWS_S3_ENDPOINT_URL<br/>bucket privado| S3[(MinIO / S3)]
    WEB -->|CLAMAV_HOST:3310<br/>INSTREAM| AV[ClamAV]
    WEB -->|EMAIL_URL| SMTP[Servidor de correo]
    WRK -->|EMAIL_URL| SMTP
```

### Conexiones, una por una

| Conexión | Variable | Dónde se lee | Detalles |
| --- | --- | --- | --- |
| **PostgreSQL** | `DATABASE_URL` | `config/settings/base.py` (`env.db`) | Formato `postgres://usuario:clave@host:5432/base`. Cada petición web corre en una transacción (`ATOMIC_REQUESTS = True`). Las transiciones de estado y el ingreso por código usan `select_for_update` para evitar condiciones de carrera. |
| **Redis (cola)** | `REDIS_URL` | `base.py` (`CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`) | Broker y resultados de Celery. |
| **Redis (caché)** | `REDIS_URL` | `base.py` (`CACHES`) | Guarda los contadores del límite de intentos del ingreso por código. Con la misma `REDIS_URL`, cola y caché comparten la base lógica de Redis. Vaciarla borra también esos contadores. |
| **Almacenamiento de objetos** | `AWS_STORAGE_BUCKET_NAME`, `AWS_S3_ENDPOINT_URL`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | `base.py` (`STORAGES["default"]`, `django-storages`) | MinIO en local, S3 en producción (`AWS_S3_ENDPOINT_URL` vacío usa AWS). El bucket es **privado**: ACL privada, sin acceso anónimo, nombres de objeto sin datos personales. Las credenciales las toma `boto3` del entorno. |
| **Antivirus** | `CLAMAV_HOST`, `CLAMAV_PUERTO` (3310), `CLAMAV_ESPERA` (30 s) | `apps/postulaciones/cargue_seguro.py` | Habla con `clamd` por TCP (protocolo `INSTREAM`). Vacío = sin revisión, solo para desarrollo. En producción es obligatorio y el arranque falla si falta. Si está configurado y no responde, se rechaza el cargue: nunca se guarda un archivo sin revisar. |
| **Correo** | `EMAIL_URL`, `DEFAULT_FROM_EMAIL`, `SITIO_URL` | `base.py` (`env.email_url`) | `consolemail://` imprime los correos en la consola (desarrollo). Ejemplo SMTP: `smtp+tls://usuario:clave@servidor:587`. `SITIO_URL` arma los enlaces de los correos. |

### Servicios de `docker-compose.yml` (solo desarrollo)

| Servicio | Imagen | Puerto en tu equipo | Para qué |
| --- | --- | --- | --- |
| `web` | build local (`requirements/dev.txt`) | `127.0.0.1:8000` | `migrate` y `runserver`; el código está montado como volumen |
| `worker` | build local | no expone | `celery -A config worker --beat`: tareas y programación |
| `db` | `postgres:17` | `127.0.0.1:15432` | Base de datos. El puerto 15432 es solo para herramientas externas (pgAdmin, DBeaver); entre contenedores se usa `db:5432` |
| `redis` | `redis:7-alpine` | no expone | Cola y caché |
| `minio` | `cgr.dev/chainguard/minio` | `127.0.0.1:9001` (consola) | Almacenamiento de objetos |
| `minio-init` | `cgr.dev/chainguard/minio-client` | no expone | Crea el bucket privado la primera vez y termina |
| `antivirus` | `clamav/clamav:stable` | no expone | Opcional (perfil `antivirus`); usa ~1,5 GB de RAM y tarda minutos en bajar las firmas |

**Conectarse a la base local desde una herramienta externa:** servidor `127.0.0.1`, puerto `15432` (o el de `POSTGRES_PUERTO`), base y usuario `foest`, y la contraseña de `POSTGRES_PASSWORD` en tu `.env`. Todos los puertos se publican solo en `127.0.0.1`.

**Probar el antivirus en local:** pon `CLAMAV_HOST=antivirus` en `.env` y arranca con `docker compose --profile antivirus up`.

### Entornos de configuración

La configuración vive en `config/settings/`. Se elige con `DJANGO_SETTINGS_MODULE`.

| Módulo | Uso | Diferencias |
| --- | --- | --- |
| `base` | Común | Todo lo anterior. Lee `.env` si existe y las variables del sistema |
| `dev` | Local con Docker | `DEBUG = True` |
| `test` | `pytest` | SQLite en memoria si no hay `DATABASE_URL`; almacenamiento en memoria; correo en memoria; Celery síncrono; caché local; sin antivirus; hash de contraseña rápido |
| `prod` | Producción | `DEBUG = False`, HTTPS forzado, cookies seguras, HSTS de un año, `CLAMAV_HOST` obligatorio, registro a consola |

## Variables de entorno

Se copian de `.env.example` a `.env` (el `.env` nunca se sube al repositorio).

| Variable | Obligatoria | Ejemplo / valor por defecto | Descripción |
| --- | --- | --- | --- |
| `DJANGO_SETTINGS_MODULE` | Sí | `config.settings.dev` | Entorno |
| `DJANGO_SECRET_KEY` | Sí | — | Clave secreta. También firma las huellas de los códigos de acceso: si cambia, los códigos pendientes dejan de valer |
| `DJANGO_DEBUG` | No | `False` | Solo desarrollo |
| `DJANGO_ALLOWED_HOSTS` | Sí en prod | `localhost,127.0.0.1` | Lista separada por comas |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Sí en prod | `https://foest.ejemplo.gov.co` | Orígenes HTTPS del sitio |
| `DATABASE_URL` | Sí | `postgres://foest:foest_local@db:5432/foest` | Conexión a PostgreSQL |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Solo compose | `foest` / `foest` / `foest_local` | Crean la base del contenedor `db`; deben coincidir con `DATABASE_URL` |
| `REDIS_URL` | No | `redis://redis:6379/0` | Cola y caché |
| `AWS_STORAGE_BUCKET_NAME` | No | `foest-documentos` | Bucket privado de soportes |
| `AWS_S3_ENDPOINT_URL` | Local | `http://minio:9000` | Vacío en AWS S3 |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Sí | `foest` / `foest_local_minio` | Credenciales del almacenamiento (en local, también las de MinIO) |
| `EMAIL_URL` | No | `consolemail://` | Transporte de correo |
| `DEFAULT_FROM_EMAIL` | No | `FOEST <no-responder@foest.local>` | Remitente |
| `SITIO_URL` | No | `http://localhost:8000` | Dirección pública, para los enlaces de los correos |
| `CLAMAV_HOST`, `CLAMAV_PUERTO`, `CLAMAV_ESPERA` | Sí en prod | vacío / `3310` / `30` | Antivirus |
| `WEB_PUERTO`, `POSTGRES_PUERTO`, `MINIO_CONSOLA_PUERTO` | No | `8000` / `15432` / `9001` | Puertos publicados en tu equipo (cámbialos si están ocupados) |

Los valores `foest_local…` son solo para desarrollo. En producción las credenciales se inyectan por variables de entorno o por un gestor de secretos, nunca en el repositorio.

## Primer arranque

Requisitos: Docker Desktop y Git. Python 3.12 o superior solo si se quieren correr las pruebas fuera de Docker.

```bash
cp .env.example .env          # en Windows: copy .env.example .env
docker compose up --build
docker compose exec web python manage.py createsuperuser
docker compose exec web python manage.py cargar_datos_demo   # opcional: datos ficticios para probar
```

- Aplicación: http://localhost:8000
- Administración: http://localhost:8000/admin
- Gestor (personal FOEST): http://localhost:8000/gestor/
- Chequeo de salud: http://localhost:8000/salud/ (responde 200 con `{"estado": "ok"}`, o 503 si falla la base de datos; no expone datos)
- Consola de MinIO (archivos): http://localhost:9001

`web` ejecuta `migrate` al arrancar. Las migraciones crean los roles y cargan los municipios de Colombia. `cargar_datos_demo` solo corre con `DEBUG=True`. Carga una convocatoria, un régimen, requisitos, reglas de cálculo y tres usuarios ficticios (`revisor@foest.local`, `coordinador@foest.local` y `estudiante@foest.local`); al terminar imprime las direcciones y las credenciales de prueba. Sus valores (SMMLV, tarifas, porcentajes) son de ejemplo.

Con `EMAIL_URL=consolemail://`, el código de ingreso del beneficiario aparece en los registros del contenedor `web`:

```bash
docker compose logs -f web
```

## Estructura del código

| Carpeta | Contenido |
| --- | --- |
| `config/` | Configuración de Django por entorno (`dev`, `test`, `prod`), rutas (`urls.py`) y Celery (`celery.py`) |
| `apps/nucleo/` | Usuario, persona, contacto, roles, ingreso por código, motor de estados genérico y auditoría |
| `apps/catalogos/` | Instituciones, programas (SNIES), municipios, destinos de transporte, salario mínimo anual |
| `apps/convocatorias/` | Convocatorias, cortes, regímenes, tipos de documento, matriz de requisitos y reglas de cálculo |
| `apps/postulaciones/` | Postulación, formulario GE-F041, documentos y archivos, cargue seguro, cálculo de beneficios, avisos por correo, subsanación, importador, portal del beneficiario |
| `apps/gestor/` | Panel del personal FOEST: bandeja, revisión, radicado, cálculo |
| `apps/reportes/` | Exportación de postulaciones a Excel con el formato de la base oficial (`exportar.py`). No tiene modelos propios |
| `templates/`, `static/` | Plantillas HTML (portal, gestor, acceso, correos) y archivos estáticos |
| `tests/` | Pruebas automáticas (pytest) |
| `docs/` | Diseño y reglas de desarrollo |
| `datos/` | **Local y excluida de git**: bases Excel reales |

Archivos clave para orientarse:

| Archivo | Qué contiene |
| --- | --- |
| `apps/nucleo/estados.py` | Motor de estados genérico (`MaquinaEstados`) |
| `apps/postulaciones/estados.py` | Las transiciones de la postulación y del documento, con sus roles y condiciones |
| `apps/postulaciones/servicios.py` | Reglas de negocio: proponer trámite y régimen, generar el checklist, reutilizar archivos, cargar, revisar, radicar |
| `apps/postulaciones/calculos.py` | Cálculo del valor de cada beneficio según la regla del régimen |
| `apps/postulaciones/cargue_seguro.py` | Validación de archivos, fotos a PDF y antivirus |
| `apps/postulaciones/formulario.py`, `formulario_pdf.py` | Campos obligatorios del GE-F041 y su PDF para firmar |
| `apps/reportes/exportar.py` | Libro de Excel con la hoja `BASE DE DATOS` y dos hojas de apoyo |
| `apps/postulaciones/subsanacion.py` | Plazos de corrección y cierre de vencidos |
| `apps/postulaciones/avisos.py`, `tasks.py` | Correos de aviso y tareas de Celery |
| `apps/nucleo/acceso.py` | Ingreso por código, límites de intentos y vinculación con la persona |

Convención de capas: las vistas son delgadas; la lógica va en servicios. **Un módulo no escribe en las tablas de otro**: lo usa a través de sus servicios.

## Modelo de datos

Todas las tablas de negocio usan llave `UUID` y los campos `creado_en` y `actualizado_en` (`ModeloBase`).

```mermaid
erDiagram
    Usuario ||--o| Persona : "tiene"
    Persona ||--o{ Contacto : "versiones"
    Persona ||--o{ DocumentoIdentidadHistorico : "cambios de documento"
    Persona ||--o{ Postulacion : "hace"
    Persona ||--o{ Archivo : "es dueña de"
    Convocatoria ||--o{ Corte : "tiene"
    Convocatoria ||--o{ Postulacion : "recibe"
    Regimen ||--o{ Postulacion : "rige"
    Regimen ||--o{ Requisito : "define"
    Regimen ||--o{ ReglaCalculo : "define"
    TipoDocumento ||--o{ Requisito : "se pide en"
    Postulacion ||--o| DatosAcademicos : "tiene"
    Postulacion ||--o| FormularioSolicitud : "tiene"
    Postulacion ||--o{ BeneficioSolicitado : "pide"
    Postulacion ||--o{ DocumentoRequerido : "checklist"
    Requisito ||--o{ DocumentoRequerido : "origina"
    Archivo ||--o{ DocumentoRequerido : "lo cubre"
    DocumentoRequerido ||--o{ RevisionDocumento : "historial"
    Institucion ||--o{ Programa : "ofrece"
    Programa ||--o{ DatosAcademicos : "cursa"
    ReglaCalculo ||--o{ BeneficioSolicitado : "calcula"
    DestinoTransporte ||--o{ BeneficioSolicitado : "destino"
```

Ideas que conviene tener claras:

- **`Persona` es distinta de `Usuario`.** Una persona puede existir sin cuenta (los históricos importados). Para vincular una cuenta a una persona ya registrada, el beneficiario debe dar su documento y las fechas (nacimiento y expedición) deben coincidir con las guardadas, y la persona no puede tener otra cuenta; así nadie toma el expediente de otro conociendo solo la cédula. También puede vincularse con el botón "Sí, soy yo" si su correo coincide con el de la base y pertenece a una sola persona. Si nada coincide, se le pide acudir a FOEST.
- **`Archivo` pertenece a la persona, no a la postulación.** Se reutiliza entre semestres (diploma, ICFES y escolaridad no se repiten; la cédula solo si cambió). `DocumentoRequerido` es la fila del checklist de una postulación y apunta al archivo que la cubre.
- **La matriz de requisitos** (`Requisito`) dice qué documentos pide cada **régimen** para cada **trámite** (Primera vez, Renovación, Reintegro) y beneficio. Al crear una postulación se genera su checklist a partir de ella.
- **`Contacto` se versiona**: cada postulación apunta al contacto con el que se postuló.
- **`RegistroAuditoria` es de solo inserción**: `save` falla al modificar y `delete` siempre falla. Guarda quién, qué, estado antes y después, y la IP.
- **`CodigoAcceso`** guarda solo la huella (HMAC con la clave secreta) del código, nunca el código.
- Una persona solo puede tener **una postulación por convocatoria**, salvo que la anterior haya quedado en *No cumple* o *Renuncia* (restricción única condicional, `postulaciones/0003`).
- Los catálogos (`apps/catalogos`) y la matriz se administran desde `/admin/`.

Regímenes de referencia: Acuerdo 012/2016, 02/2023 y 023/2025. Un reintegro conserva el régimen anterior si sigue amparado por la transición.

## Flujos principales

### Ciclo de vida de una postulación

```mermaid
stateDiagram-v2
    [*] --> Borrador
    Borrador --> Presentada: beneficiario envía<br/>(convocatoria abierta, datos y documentos completos)
    Presentada --> EnRevision: revisor
    EnRevision --> Subsanacion: revisor<br/>(hay documentos observados)
    Subsanacion --> EnRevision: beneficiario corrige
    Subsanacion --> NoCumple: vence el plazo<br/>(tarea programada o coordinador)
    EnRevision --> CasoJunta: revisor
    EnRevision --> CasoDNP: revisor
    EnRevision --> Cumple: revisor<br/>(radicado y todos los documentos aprobados)
    CasoJunta --> Cumple: coordinador
    CasoDNP --> Cumple: coordinador
    EnRevision --> NoCumple: revisor
    CasoJunta --> NoCumple: coordinador
    CasoDNP --> NoCumple: coordinador
    Borrador --> Extemporanea: coordinador
    Presentada --> Extemporanea: coordinador
    Borrador --> Renuncia: dueño o coordinador
    Presentada --> Renuncia: dueño o coordinador
    EnRevision --> Renuncia: dueño o coordinador
    Subsanacion --> Renuncia: dueño o coordinador
```

Estados finales: `Cumple`, `No cumple`, `Renuncia`, `Extemporánea`.

Cada documento tiene su propia máquina de estados: `Pendiente` / `Reutilizado` → `En revisión` → `Cumple`, `Subsanable` (observado, con plazo) o `No cumple`.

**El motor de estados es la única vía para cambiar un estado.** Cada transición declara quién la puede hacer (`roles`, `dueno`, `sistema`), qué condiciones deben cumplirse y qué efectos produce. Cada cambio se hace con la fila bloqueada, dentro de una transacción, y queda en la auditoría. Para agregar una transición, edita la lista en `apps/postulaciones/estados.py` y agrega pruebas que la intenten con **cada** rol.

### De la postulación a la decisión

1. **Ingreso:** el beneficiario escribe su correo, recibe un código de 6 dígitos (vigencia 10 min, máximo 5 intentos, límites por correo y por IP) y se crea o reutiliza su cuenta. Después se vincula a su `Persona` por documento.
2. **Postulación:** el sistema propone el trámite y el régimen según su historial. Se genera el checklist de documentos. El beneficiario completa *Mis datos*, los datos académicos, los beneficios que pide y el formulario GE-F041.
3. **Cargue:** cada soporte pasa por `cargue_seguro` (ver [Seguridad](#seguridad)) y se guarda en el bucket privado.
4. **Envío:** la máquina de estados exige convocatoria abierta, datos de contacto, formulario completo y documentos obligatorios. El estudiante descarga el formulario en PDF (con su foto 3x4 impresa; sin foto no se puede descargar), lo firma en físico y sube el escaneado.
5. **Revisión (gestor):** el revisor valida (`Cumple`) u observa (`Subsanable`) cada documento. Si hay observaciones, la postulación pasa a *Subsanación* con **15 días hábiles** de plazo (`Convocatoria.dias_subsanacion`).
6. **Radicado:** la radicación de la carpeta física es un proceso aparte de la Alcaldía. El sistema solo registra número de sticker, fecha, número de carpeta y quién recibió. Es **obligatorio antes de "Cumple"**.
7. **Cálculo:** el gestor calcula el valor de cada beneficio con la `ReglaCalculo` del régimen. Modos: porcentaje de la matrícula, recorridos de transporte, SMDLV por mes, o valor fijo en SMMLV. El resultado y el detalle de cómo se obtuvo se guardan; el valor autorizado y el pagado se registran aparte.
8. **Decisión y aviso:** el estado final dispara un correo al estudiante.

## Seguridad

Las reglas completas están en [docs/reglas-desarrollo.md](docs/reglas-desarrollo.md). Lo esencial para un ingeniero nuevo:

- **El estado nunca se edita directamente.** Ningún formulario, serializer ni vista expone el campo `estado`. Solo el motor de estados lo cambia.
- **Permisos en el servidor.** Cada vista filtra por dueño o por rol. El gestor está protegido con `@gestor_requerido` (`apps/gestor/permisos.py`); el portal filtra por la persona de la sesión.
- **Cargue seguro** (`cargue_seguro.py`): tipo real por los primeros bytes (no por el nombre), solo PDF, JPG o PNG; máximo 10 MB el PDF que se guarda (las fotos pueden sumar hasta 50 MB antes de unirlas); rechaza PDF con contraseña o contenido activo (`/JavaScript`, `/Launch`, adjuntos); la foto 3x4 se toma con la cámara del navegador (exige HTTPS) o se carga, y se guarda como JPG recortado; las demás fotos se unen en un PDF; todas se enderezan y se les quitan los metadatos EXIF (pueden traer GPS); límite de píxeles contra "bombas" de descompresión; todo pasa por ClamAV.
- **Los archivos nunca se exponen por URL pública.** El navegador los pide a la aplicación (`ver_archivo`), que comprueba el permiso, registra cada vista en la auditoría y entrega el archivo con `Cache-Control: private, no-store`.
- **Ingreso por código:** el código se guarda solo como huella HMAC; se compara en tiempo constante; hay límites por correo y por IP; la respuesta no revela si el correo existe.
- **Sesiones:** 8 horas, renovadas con cada petición; cookies `HttpOnly`; en producción, `Secure`, HSTS y redirección a HTTPS. Contraseñas de mínimo 12 caracteres.
- **Auditoría** de solo inserción de cambios de estado, vistas de archivos, envíos de correo y exportaciones a Excel.
- **Datos reales:** nunca van al repositorio (ver [Datos reales e importación](#datos-reales-e-importación)). El borrado automático de archivos rechazados está **apagado** hasta que archivo y jurídica confirmen el plazo.
- La imagen corre como usuario sin privilegios (`foest`, uid 1000). `ruff` incluye reglas de seguridad (Bandit) y CI ejecuta `pip-audit` sobre las dependencias.

## Tareas en segundo plano

Las ejecuta el servicio `worker` (`celery -A config worker --beat`). Las tareas están en `apps/postulaciones/tasks.py`.

| Tarea | Cuándo | Qué hace |
| --- | --- | --- |
| `enviar_aviso` | Al confirmar la transacción de un cambio de estado | Envía el correo al estudiante. Reintenta hasta 5 veces con espera creciente si falla la red. Si el correo falla, el cambio de estado **no** se deshace |
| `procesar_subsanaciones` | Todos los días a las 6:15 (`America/Bogota`) | Avisa dos días hábiles antes de que venza el plazo y cierra como *No cumple* las subsanaciones vencidas |

El estudiante recibe un correo al enviar su postulación, cuando debe corregir documentos, dos días hábiles antes de que venza su plazo, al recibir sus correcciones y con la decisión final. Las postulaciones importadas no generan correos.

Debe haber **exactamente un** proceso con `--beat`; si se escalan los workers, los demás se lanzan sin esa opción. Sin Celery beat, programa en el cron del servidor:

```bash
python manage.py procesar_subsanaciones
```

`worker --beat` guarda su estado en el archivo local `celerybeat-schedule`, que está ignorado por git.

## Pruebas, calidad e integración continua

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows (en Linux/Mac: source .venv/bin/activate)
pip install -r requirements/dev.txt
pre-commit install
pytest
ruff check . && ruff format --check .
```

- Sin `DATABASE_URL`, las pruebas usan SQLite en memoria. En CI corren contra PostgreSQL 17. Para correrlas contra PostgreSQL en local, define `DATABASE_URL` antes de `pytest`.
- Las pruebas no tocan servicios externos: usan almacenamiento, correo y caché en memoria, Celery síncrono y un servidor ClamAV falso.
- Configuración de `ruff` y `pytest` en `pyproject.toml` (línea de 100 caracteres).
- `pre-commit` corre `ruff`, formato, detección de llaves privadas y archivos grandes, y **bloquea cualquier `.xlsx`, `.xls` o `.csv`**.
- GitHub Actions (`.github/workflows/ci.yml`) corre en cada PR y en cada push a `main`: estilo y seguridad con Ruff, migraciones al día (`makemigrations --check`), pruebas contra PostgreSQL y `pip-audit` de las dependencias.

Si cambias un modelo, genera la migración con `python manage.py makemigrations` y revísala. No edites migraciones ya fusionadas.

## Ramas y flujo de trabajo

Una tarea = una rama = un PR pequeño, con criterios de aceptación en la descripción. Antes de abrir el PR: `ruff check .`, `ruff format --check .` y `pytest`.

| Rama | Uso |
| --- | --- |
| `main` | Código estable |
| `develop` | Integración de la construcción de nuevas funciones |
| `support` | Correcciones y mantenimiento del sistema en uso |
| `testing` | Pruebas automáticas y verificación de calidad |
| `infrastructure` | Docker, CI, despliegue y configuración |
| `documentation` | Documentación técnica y de usuario |

Cada integrante crea su rama de tarea desde la rama que corresponda y abre el PR hacia ella. Los mensajes de commit van en español, en imperativo y cortos (`Agrega modelo de convocatoria`).

## Datos reales e importación

Las bases Excel, la hoja SISBÉN y los documentos de los beneficiarios **nunca** se suben a este repositorio. Van en una carpeta `datos/` local, excluida por `.gitignore` y bloqueada por pre-commit. En pruebas se usan datos ficticios.

### Importar las bases históricas

Copia los Excel en `datos/` y ejecuta (primero con `--simular` para ver los conteos sin guardar):

```bash
docker compose exec web python manage.py importar_bases_historicas datos/*.xlsx --simular
docker compose exec web python manage.py importar_bases_historicas datos/*.xlsx
# Un archivo cuyo nombre no trae el periodo:
docker compose exec web python manage.py importar_bases_historicas "datos/BASE OFICIAL.xlsx" --periodo 2026-1
```

- Se puede repetir sin duplicar. No modifica postulaciones hechas en la plataforma ni datos de personas que ya tienen cuenta.
- Nunca lee las hojas SISBÉN. Los archivos con contraseña se informan y se saltan.
- Las postulaciones importadas no aparecen en la bandeja del gestor, pero sí cuentan para proponer Renovación o Reintegro, y el correo de la base permite entrar con el botón "Sí, soy yo".
- Si hay dos versiones del mismo periodo, importa solo la definitiva.
- El lector (`apps/postulaciones/importador.py`) no conoce cada formato: busca la fila de encabezados por los nombres de columna conocidos, porque las bases cambian de columnas entre periodos.

### Exportar a Excel

Es el botón **Exportar a Excel** de la bandeja del gestor (`GET /gestor/exportar/`). Respeta los filtros de búsqueda, convocatoria y estado que estén aplicados; sin estado elegido exporta todo lo presentado, sin borradores ni históricos importados. Solo lo ven el Revisor y el Coordinador.

El libro trae la hoja `BASE DE DATOS`, con las columnas de la base oficial 2026-2, y dos hojas de apoyo: el formulario GE-F041 completo y el detalle de los documentos revisados. Cada exportación queda en la auditoría (`postulaciones.exportar`), con los filtros y el número de filas. Se genera en memoria con `openpyxl` y se descarga directamente; no se guarda en el servidor.

### Cargar el catálogo de programas (SNIES)

Sin este catálogo los estudiantes no pueden elegir universidad ni programa. El Coordinador lo carga desde el gestor, en **Universidades y programas (SNIES)** (`/gestor/catalogo/`): sube el Excel y una tarea en segundo plano lo importa. También puede descargar en Excel los programas cargados; ese archivo sirve para volver a cargarlo. Por consola:

```bash
docker compose exec web python manage.py importar_programas datos/Programas.xlsx
```

Lee la hoja `Programas` del listado del SNIES (o la primera que tenga sus columnas) y solo toma los programas activos. Si trae menos de la mitad de los programas actuales, no cambia nada, porque parece incompleto (por consola se puede obligar con `--forzar`). Se puede repetir: actualiza por código SNIES y marca como inactivos los programas que salen del listado, sin borrarlos.

## Producción

Alojamiento pendiente de decisión (Alcaldía o nube). El diseño sirve para ambos. Lo que cualquier despliegue necesita:

1. **Imagen:** `Dockerfile` (Python 3.12 slim, usuario sin privilegios, `gunicorn` con 3 procesos en el puerto 8000). Se construye con `requirements/base.txt` por defecto.
2. **Procesos:** `web` (el `CMD` de la imagen) y `worker` (`celery -A config worker --beat -l info`, una sola instancia con beat).
3. **Servicios:** PostgreSQL, Redis, un bucket S3 **privado** y un servidor ClamAV accesible por TCP.
4. **Variables:** `DJANGO_SETTINGS_MODULE=config.settings.prod`, `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, `DATABASE_URL`, `REDIS_URL`, las variables `AWS_*`, `CLAMAV_HOST`, `EMAIL_URL`, `DEFAULT_FROM_EMAIL` y `SITIO_URL`. Si falta `CLAMAV_HOST`, la aplicación no arranca.
5. **Proxy HTTPS:** debe enviar `X-Forwarded-Proto: https`. `prod` redirige todo a HTTPS y confía en esa cabecera.
6. **En cada despliegue:** `python manage.py migrate` y `python manage.py collectstatic --noinput` (WhiteNoise sirve los estáticos con manifiesto, así que sin `collectstatic` las plantillas fallan).
7. **Monitoreo:** `GET /salud/` para el balanceador o el monitor.
8. **Respaldos:** PostgreSQL y el bucket. La auditoría y los soportes son evidencia.

## Estado actual y pendientes

Fases del diseño (ver [docs/diseno.md](docs/diseno.md)):

| Fase | Estado en `main` |
| --- | --- |
| 0. Fundaciones | Hecha |
| 1. Modelo y catálogos | Hecha |
| 2. Importar y exportar Excel | Hecha: importador de las bases históricas y exportación a Excel desde la bandeja del gestor |
| 3. Portal del beneficiario | Hecha: ingreso por código, datos, formulario GE-F041 por fases, cargue seguro y subsanación |
| 4. Panel del revisor | Hecha: bandeja, visor, validar u observar, radicado |
| 5. Estudio y resultados | Parcial: cálculo de beneficios, decisión y avisos por correo hechos. El valor autorizado en la resolución y el pagado se registran aparte del cálculo |
| 6. Piloto y producción | Pendiente: respaldos, revisión de seguridad, piloto con un corte real |

Decisiones abiertas: alojamiento y plazo de borrado de archivos rechazados.

## Problemas frecuentes

| Síntoma | Causa y solución |
| --- | --- |
| `docker compose up` falla por puerto ocupado | Cambia `WEB_PUERTO`, `POSTGRES_PUERTO` o `MINIO_CONSOLA_PUERTO` en `.env` |
| No me llega el código de ingreso | En local el correo sale por consola: `docker compose logs -f web` |
| `ImproperlyConfigured: CLAMAV_HOST es obligatorio` | Estás con `config.settings.prod` sin antivirus. Configúralo, o usa `dev` en local |
| El cargue de archivos responde que el antivirus no está disponible | `CLAMAV_HOST` está definido pero el servicio no responde. Arranca el perfil `antivirus` o deja la variable vacía (solo en desarrollo) |
| `cargar_datos_demo` dice "Solo se permite con DEBUG=True" | Es intencional: nunca corre en producción |
| `/salud/` devuelve 503 | La aplicación no alcanza la base de datos: revisa `DATABASE_URL` |
| Error de `ManifestStaticFilesStorage` en producción | Falta `collectstatic` en el despliegue |
| Pruebas lentas o con errores de conexión | Sin `DATABASE_URL` usan SQLite en memoria; si la tienes definida en el entorno, apunta a una base que exista |
