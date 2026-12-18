# Despliegue en producción

La Secretaría despliega el sistema en su propia infraestructura (servidor propio, nube contratada
o la del proveedor de TI de la Alcaldía). El sitio web de la Alcaldía solo publica un enlace al
dominio de FOEST. Este documento es la entrega para el equipo de TI: qué necesita el sistema
y cómo se pone en marcha con `docker-compose.prod.yml`.

## Requisitos del servidor

- Linux de 64 bits (Ubuntu 24.04 o similar) con Docker y Docker Compose.
- **4 GB de RAM** como mínimo (el antivirus usa ~1,5 GB), 2 vCPU y 40 GB de disco, más el
  espacio de los documentos si se guardan en el mismo servidor (calcule ~20 MB por postulación).
- Puertos 80 y 443 abiertos a internet; el acceso administrativo (SSH) solo desde la red de TI.
- Un dominio propio (no hay subdominio .gov.co), por ejemplo `foesttocancipa.com.co`, con registro `A` hacia el servidor. Ese es
  el enlace que se publica en el sitio web.
- Una cuenta de correo saliente (SMTP) con SPF y DKIM para enviar códigos de ingreso y avisos.
- Datos personales (Ley 1581): si el servidor está en una nube fuera de Colombia, debe ser un
  país con nivel adecuado según la SIC (Estados Unidos sí; Brasil no) y con contrato de
  transmisión con el proveedor.

## Qué corre en el servidor

| Servicio | Para qué |
|---|---|
| `caddy` | HTTPS automático con Let's Encrypt. Único servicio expuesto (80 y 443). |
| `web` | Django con Gunicorn: 3 procesos × 4 hilos = 12 peticiones simultáneas. |
| `migrar` | Aplica migraciones antes de arrancar `web` y `worker`. |
| `worker` | Celery: correos de aviso. |
| `beat` | Programador diario (subsanaciones). **Uno solo**, nunca duplicarlo. |
| `db` | PostgreSQL 17. |
| `redis` | Cola de tareas, límites de intentos de ingreso y caché. |
| `antivirus` | ClamAV, obligatorio en producción. |
| `minio` | Opcional (perfil `minio`): documentos en el mismo servidor si no hay S3. |

Si TI ya tiene un proxy o balanceador con certificado, puede quitar `caddy` y enviar el tráfico
a `web:8000` con la cabecera `X-Forwarded-Proto: https` y un límite de 25 MB por petición.

## Pasos

1. En el servidor:
   ```bash
   git clone https://github.com/bdherrera/foest_registro.git /opt/foest && cd /opt/foest
   cp .env.prod.example .env.prod   # y llenar todos los valores
   ```
2. Documentos: con S3 (o compatible), un bucket privado con cifrado y versionado. Sin S3, use
   el perfil `minio` y `AWS_S3_ENDPOINT_URL=http://minio:9000` en `.env.prod`.
3. Arrancar (agregue `--profile minio` si eligió MinIO):
   ```bash
   docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
   docker compose -f docker-compose.prod.yml exec web python manage.py createsuperuser
   ```
   El antivirus tarda unos minutos en bajar sus firmas; `web` arranca cuando esté listo.
4. Programar el respaldo diario (`despliegue/respaldo.sh`) con cron, incluir la carpeta de
   respaldos y el volumen de documentos en el sistema de respaldo de TI, y probar una
   restauración.
5. Verificar `https://<dominio>/salud/` y publicar el enlace en el sitio web.

Para actualizar: `git pull` y el mismo `up -d --build`. Las migraciones se aplican solas.

## Concurrencia y peticiones duplicadas

El sistema ya resiste doble clic, dos pestañas y dos revisores a la vez:

- **En la base de datos** (la protección real): bloqueos por fila (`select_for_update`) en
  iniciar postulación, cargar documento, guardar el formulario, revisar documentos y cambiar
  estados; restricciones únicas para "una postulación activa por convocatoria", "radicado único
  por convocatoria" y "versión de archivo única". Pruebas en `tests/test_concurrencia.py`.
- **En el navegador**: al enviar un formulario el botón se deshabilita (`static/js/envio-unico.js`).
- **Después de guardar** se redirige (patrón POST → redirección → GET): recargar la página no
  repite el envío.
- **Tareas**: un único `beat`; los cierres de subsanación pasan por el motor de estados, que
  vuelve a verificar el estado bajo bloqueo, así que correrlos dos veces no hace daño.
- **Ingreso por código**: límites por IP y por correo en Redis (compartidos entre procesos).

## Si crece

- Base de datos administrada (PostgreSQL) cambiando `DATABASE_URL`.
- Más procesos `web` o un segundo servidor detrás de un balanceador; `beat` sigue siendo uno y
  Redis pasa a ser compartido.
