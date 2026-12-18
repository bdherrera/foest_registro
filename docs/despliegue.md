# Despliegue en producción

Un solo servidor con Docker Compose (`docker-compose.prod.yml`) y los documentos en un bucket S3
privado. Alcanza para la carga de FOEST (unas 900 postulaciones por periodo, picos al cierre de
convocatoria) y se puede escalar sin cambiar el código.

## Qué corre en el servidor

| Servicio | Para qué |
|---|---|
| `caddy` | HTTPS automático con Let's Encrypt. Único puerto abierto a internet (80 y 443). |
| `web` | Django con Gunicorn: 3 procesos × 4 hilos = 12 peticiones simultáneas. |
| `migrar` | Aplica migraciones antes de arrancar `web` y `worker`. |
| `worker` | Celery: correos de aviso. |
| `beat` | Programador diario (subsanaciones). **Uno solo**, nunca duplicarlo. |
| `db` | PostgreSQL 17. |
| `redis` | Cola de tareas, límites de intentos de ingreso y caché. |
| `antivirus` | ClamAV, obligatorio en producción. Usa ~1,5 GB de RAM. |

Servidor recomendado: **AWS Lightsail, Virginia (us-east-1), 4 GB de RAM, 2 vCPU** (~24 USD/mes)
más el bucket S3 y respaldos (~2-5 USD/mes). Con 2 GB no cabe el antivirus.

## Pasos

1. Crear el servidor Lightsail (Ubuntu 24.04), IP estática, y abrir solo 22 (desde la IP de la
   oficina), 80 y 443. Instalar Docker y la AWS CLI.
2. En S3: bucket de documentos y bucket de respaldos, ambos con *Block Public Access*, cifrado
   y versionado. Un usuario IAM con permisos solo sobre esos dos buckets.
3. DNS: registro `A` del subdominio (p. ej. `foest.tocancipa.gov.co`) apuntando a la IP estática.
4. En el servidor:
   ```bash
   git clone https://github.com/bdherrera/foest_registro.git /opt/foest && cd /opt/foest
   cp .env.prod.example .env.prod   # y llenar todos los valores
   docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
   docker compose -f docker-compose.prod.yml exec web python manage.py createsuperuser
   ```
   El antivirus tarda unos minutos en bajar sus firmas; `web` arranca cuando esté listo.
5. Programar el respaldo diario (`despliegue/respaldo.sh`) con cron y probar una restauración.
6. Activar snapshots automáticos del servidor en Lightsail.

Para actualizar: `git pull` y el mismo `up -d --build`. Las migraciones se aplican solas.

## Concurrencia y peticiones duplicadas

El sistema ya resiste doble clic, dos pestañas y dos revisores a la vez:

- **En la base de datos** (la protección real): bloqueos por fila (`select_for_update`) en
  iniciar postulación, cargar documento, guardar el formulario, revisar documentos y cambiar
  estados; restricciones únicas para "una postulación activa por convocatoria", "radicado único
  por convocatoria" y "versión de archivo única". Pruebas en `tests/test_concurrencia.py`.
- **En el navegador**: al enviar un formulario el botón se deshabilita (`static/js/envio-unico.js`).
- **Después de guardar** siempre se redirige (patrón POST → redirección → GET): recargar la
  página no repite el envío.
- **Tareas**: un único `beat`; los cierres de subsanación pasan por el motor de estados, que
  vuelve a verificar el estado bajo bloqueo, así que correrlos dos veces no hace daño.
- **Ingreso por código**: límites por IP y por correo en Redis (compartidos entre procesos).

## Si crece

- Base de datos a **Amazon RDS** (respaldos y parches administrados) cambiando `DATABASE_URL`.
- Más procesos `web` o un segundo servidor detrás de un balanceador; `beat` sigue siendo uno.
- Redis administrado (ElastiCache) si se separan servidores.
