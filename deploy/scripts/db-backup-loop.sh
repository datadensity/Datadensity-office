#!/bin/sh
# Runs in the db-backup container: one compressed pg_dump a day at 02:30 UTC,
# keeping KEEP_DAYS days. Connection settings come from PG* environment variables.
#   db-backup-loop.sh          the daily loop (the container's entrypoint)
#   db-backup-loop.sh once     one backup now (deploy.sh runs this before migrating)
set -eu

backup() {
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  file="/backups/ledgerpilot-$stamp.dump"
  if pg_dump --format=custom --no-owner --file="$file.partial"; then
    mv "$file.partial" "$file"
    echo "db-backup: wrote $file ($(du -h "$file" | cut -f1))"
  else
    rm -f "$file.partial"
    echo "db-backup: FAILED" >&2
  fi
  find /backups -name 'ledgerpilot-*.dump' -mtime +"${KEEP_DAYS:-14}" -delete
}

if [ "${1:-}" = "once" ]; then
  backup
  exit 0
fi

while true; do
  now=$(date -u +%s)
  next=$(date -u -d "$(date -u +%Y-%m-%d) 02:30" +%s 2>/dev/null || echo $((now + 86400)))
  [ "$next" -le "$now" ] && next=$((next + 86400))
  sleep $((next - now))
  backup
done
