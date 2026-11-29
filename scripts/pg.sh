#!/usr/bin/env bash
# Local Postgres for Kita without Docker: Postgres.app's binaries (17 + pgvector). Data lives in
# an APFS sparse image on the external SSD (the SSD is exFAT, where macOS's `._` files break
# initdb). Port 5435 so it can run next to other local clusters.
#   scripts/pg.sh init | up | down | status | psql
# Then: export KITA_DATABASE_URL=postgresql+psycopg://kita:kita@localhost:5435/kita
set -euo pipefail

PGBIN="${KITA_PGBIN:-/Applications/Postgres.app/Contents/Versions/17/bin}"
IMAGE="${KITA_PGIMAGE:-/Volumes/SSD/kita-db.sparsebundle}"
PGDATA="${KITA_PGDATA:-/Volumes/KitaDB/pgdata}"
PGPORT="${KITA_PGPORT:-5435}"

die() { echo "error: $*" >&2; exit 1; }
[ -x "$PGBIN/pg_ctl" ] || die "Postgres binaries not found at $PGBIN (install Postgres.app or set KITA_PGBIN)"

mount_image() {
  [ -d /Volumes/KitaDB ] && return 0
  [ -e "$IMAGE" ] || return 0  # no image: PGDATA is a plain directory
  hdiutil attach "$IMAGE" -nobrowse -owners on >/dev/null
}
mount_image

case "${1:-}" in
  init)
    [ -f "$PGDATA/PG_VERSION" ] && { echo "cluster already exists at $PGDATA"; exit 0; }
    "$PGBIN/initdb" -D "$PGDATA" -U kita --encoding=UTF8 --locale=C --auth=trust
    "$0" up
    "$PGBIN/psql" -p "$PGPORT" -U kita -d postgres -c "ALTER ROLE kita WITH PASSWORD 'kita';"
    "$PGBIN/psql" -p "$PGPORT" -U kita -d postgres -c "CREATE DATABASE kita OWNER kita;"
    echo "initialized kita on port $PGPORT (data at $PGDATA)"
    ;;
  up)
    if "$PGBIN/pg_ctl" -D "$PGDATA" status >/dev/null 2>&1; then
      echo "already running"
    else
      [ -d "$PGDATA" ] || die "no cluster at $PGDATA; run: $0 init"
      "$PGBIN/pg_ctl" -D "$PGDATA" -o "-p $PGPORT -k /tmp" -l "$PGDATA/server.log" -w start
    fi
    ;;
  down) "$PGBIN/pg_ctl" -D "$PGDATA" -m fast stop 2>/dev/null && echo "stopped" || echo "not running" ;;
  status) "$PGBIN/pg_ctl" -D "$PGDATA" status || true ;;
  psql) shift; exec "$PGBIN/psql" -h localhost -p "$PGPORT" -U kita -d kita "$@" ;;
  *) die "usage: $0 init|up|down|status|psql" ;;
esac
