#!/usr/bin/env bash
# Restore the platform database from a nightly dump (docs/operations.md).
#
#   deploy/scripts/restore-db.sh                      list the dumps
#   deploy/scripts/restore-db.sh ledgerpilot-<stamp>.dump
#
# Stops the API and workers, replaces the database, runs migrations, starts again.
# The spreadsheets are not touched: they live in each organisation's Drive.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ $# -eq 0 ]]; then
  docker compose run --rm --no-deps --entrypoint ls db-backup -lh /backups
  exit 0
fi
dump=$1
read -r -p "Replace the live database with $dump? Type RESTORE: " answer
[[ $answer == "RESTORE" ]] || { echo "Cancelled."; exit 1; }

docker compose stop api worker
docker compose run --rm --no-deps --entrypoint sh db-backup -c \
  "pg_restore --clean --if-exists --no-owner --dbname=\$PGDATABASE /backups/$dump"
docker compose run --rm migrate
docker compose up -d api worker
echo "Restored $dump. Check Settings → Background work for jobs that were queued after the dump."
