#!/usr/bin/env bash
# Starts the API and the web app in one container (Render free plan, D-042).
# Migrations run first; if either process stops, the container exits and
# Render starts it again.
set -euo pipefail

# Render sets RENDER_EXTERNAL_URL (https://<service>.onrender.com). The API
# derives its frontend, CORS, webhook and Google redirect addresses from APP_URL.
export APP_URL="${APP_URL:-${RENDER_EXTERNAL_URL:-}}"

cd /app
echo "start: applying migrations"
alembic upgrade head

uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --proxy-headers &
api=$!

HOSTNAME=0.0.0.0 PORT="${PORT:-10000}" node /web/server.js &
web=$!

trap 'kill -TERM "$api" "$web" 2>/dev/null' TERM INT
# Whichever stops first ends the container.
set +e
wait -n "$api" "$web"
status=$?
kill -TERM "$api" "$web" 2>/dev/null || true
wait || true
exit "$status"
