#!/usr/bin/env bash
# Respaldo diario de PostgreSQL. Se programa en el servidor con cron, por ejemplo:
#   30 2 * * * cd /opt/foest && bash despliegue/respaldo.sh >> /var/log/foest-respaldo.log 2>&1
# Deja el archivo en RESPALDO_CARPETA y, si RESPALDO_BUCKET tiene valor, lo copia a S3 (requiere
# la AWS CLI). Los documentos se respaldan con el sistema de respaldo de TI (volumen miniodata)
# o con el versionado del bucket S3.
set -euo pipefail

. ./.env.prod
FECHA=$(date +%Y-%m-%d_%H%M)
mkdir -p "${RESPALDO_CARPETA}"
ARCHIVO="${RESPALDO_CARPETA}/foest_${FECHA}.dump"

docker compose -f docker-compose.prod.yml exec -T db \
  pg_dump -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" --format=custom > "${ARCHIVO}"
echo "Respaldo listo: ${ARCHIVO}"

if [[ -n "${RESPALDO_BUCKET:-}" ]]; then
  aws s3 cp "${ARCHIVO}" "s3://${RESPALDO_BUCKET}/postgres/" --sse AES256
  echo "Copiado a s3://${RESPALDO_BUCKET}/postgres/"
fi

# Conserva 30 días de respaldos en el servidor.
find "${RESPALDO_CARPETA}" -name 'foest_*.dump' -mtime +30 -delete
