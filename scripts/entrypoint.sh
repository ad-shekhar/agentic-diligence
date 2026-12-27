#!/usr/bin/env bash
set -euo pipefail

export AGD_DEFAULT_OUTPUT_DIR="${AGD_DEFAULT_OUTPUT_DIR:-/tmp/agd-artifacts}"
mkdir -p "${AGD_DEFAULT_OUTPUT_DIR}"

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
  echo "[agd] Running Alembic database migrations..."
  alembic upgrade head
fi

PORT="${PORT:-8000}"
echo "[agd] Starting uvicorn on 0.0.0.0:${PORT}..."
exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port "${PORT}" \
  --workers 1 \
  --proxy-headers \
  --forwarded-allow-ips='*'
