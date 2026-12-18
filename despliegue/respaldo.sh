#!/usr/bin/env bash
# Respaldo diario de PostgreSQL a S3. Se programa en el servidor con cron, por ejemplo:
#   30 2 * * * cd /opt/foest && bash despliegue/respaldo.sh >> /var/log/foest-respaldo.log 2>&1
# Requiere la AWS CLI en el servidor y RESPALDO_BUCKET en .env.prod. Los documentos ya están
# en S3; active el versionado del bucket de documentos para poder recuperar borrados.
set -euo pipefail

. ./.env.prod
FECHA=$(date +%Y-%m-%d_%H%M)
DESTINO="s3://${RESPALDO_BUCKET}/postgres/foest_${FECHA}.dump"

docker compose -f docker-compose.prod.yml exec -T db \
  pg_dump -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" --format=custom \
  | aws s3 cp - "${DESTINO}" --sse AES256

echo "Respaldo listo: ${DESTINO}"
