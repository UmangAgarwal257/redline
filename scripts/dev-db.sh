#!/usr/bin/env bash
# Run a private Postgres for local development, as your own user (no sudo).
# Data lives in .pgdata/ (gitignored). Usage: scripts/dev-db.sh start|stop|status
set -euo pipefail
cd "$(dirname "$0")/.."
PGBIN="$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -1)"
DATA=".pgdata"
PORT="${REDLINE_PGPORT:-5433}"

case "${1:-start}" in
  start)
    if [ ! -d "$DATA" ]; then
      "$PGBIN/initdb" -D "$DATA" -U redline --auth=trust >/dev/null
      echo "Created database cluster in $DATA"
    fi
    if ! "$PGBIN/pg_ctl" -D "$DATA" status >/dev/null 2>&1; then
      "$PGBIN/pg_ctl" -D "$DATA" -l "$DATA/server.log" -o "-p $PORT -k /tmp -c listen_addresses=localhost" start >/dev/null
    fi
    "$PGBIN/createdb" -h localhost -p "$PORT" -U redline redline 2>/dev/null || true
    "$PGBIN/createdb" -h localhost -p "$PORT" -U redline redline_test 2>/dev/null || true
    echo "Postgres running: DATABASE_URL=postgresql://redline@localhost:$PORT/redline"
    ;;
  stop) "$PGBIN/pg_ctl" -D "$DATA" stop ;;
  status) "$PGBIN/pg_ctl" -D "$DATA" status ;;
  *) echo "usage: $0 start|stop|status" >&2; exit 2 ;;
esac
