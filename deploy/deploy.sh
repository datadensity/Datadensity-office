#!/usr/bin/env bash
# Build and (re)start LedgerPilot on this server. Safe to run repeatedly.
#
#   ./deploy.sh            build the checked-out code and roll it out
#   ./deploy.sh --pull     git pull first
#
# Migrations run in the one-off `migrate` service before the API and workers
# start. If they fail, the running version keeps serving.
set -euo pipefail
cd "$(dirname "$0")"

for f in .env backend.env; do
  [[ -f $f ]] || { echo "Missing deploy/$f — copy $f.example and fill it in (docs/deployment.md)." >&2; exit 1; }
done
# shellcheck disable=SC1091
source .env

if [[ ${1:-} == "--pull" ]]; then
  git -C .. pull --ff-only
fi

export RELEASE
RELEASE=$(git -C .. rev-parse --short HEAD 2>/dev/null || date -u +%Y%m%d%H%M)
echo "==> Building release $RELEASE"
docker compose build --pull

echo "==> Backing up the database, then migrating"
docker compose up -d postgres redis db-backup
if docker compose exec -T postgres psql -U ledgerpilot -d ledgerpilot -tAc \
    "select 1 from information_schema.tables where table_name = 'alembic_version'" | grep -q 1; then
  docker compose exec -T db-backup sh /usr/local/bin/db-backup-loop.sh once
fi
docker compose run --rm migrate

echo "==> Starting"
docker compose up -d --remove-orphans

echo "==> Waiting for https://api.$DOMAIN/api/v1/health/ready"
for _ in $(seq 1 30); do
  if curl -fsS "https://api.$DOMAIN/api/v1/health/ready" >/dev/null 2>&1; then
    echo "==> Release $RELEASE is live: https://app.$DOMAIN"
    docker image prune -f --filter "until=168h" >/dev/null
    exit 0
  fi
  sleep 5
done
echo "The API did not become ready. Check: docker compose logs --tail=100 api" >&2
exit 1
