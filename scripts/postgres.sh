#!/usr/bin/env bash
# Start (creating on first run) a private PostgreSQL 16 cluster on a unix socket.
# Usage: postgres.sh [start|stop]
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PGBIN=${PGBIN:-$(ls -d /usr/lib/postgresql/*/bin 2>/dev/null | sort -V | tail -n 1)}
PGBIN=${PGBIN:-$(pg_config --bindir 2>/dev/null)}
[ -x "$PGBIN/initdb" ] || { echo "PostgreSQL 16 server binaries not found: set PGBIN" >&2; exit 1; }
# Root hands the cluster to the "postgres" account, which cannot reach into a private checkout.
if [ "$(id -u)" = 0 ]; then DEFAULT=/var/tmp/cleanforget-pg; else DEFAULT=$ROOT/.local/pg; fi
PGDIR=${CF_PGDIR:-$DEFAULT}
PORT=${CF_PGPORT:-5433}

# initdb refuses to run as root, so root delegates to the "postgres" account.
as_pg() { if [ "$(id -u)" = 0 ]; then runuser -u postgres -- "$@"; else "$@"; fi; }

mkdir -p "$PGDIR"
if [ "$(id -u)" = 0 ]; then chown postgres:postgres "$PGDIR"; fi
chmod 700 "$PGDIR"

if [ "${1:-start}" = stop ]; then as_pg "$PGBIN/pg_ctl" -D "$PGDIR/db" stop; exit; fi

[ -f "$PGDIR/db/PG_VERSION" ] ||
  as_pg "$PGBIN/initdb" -D "$PGDIR/db" -U postgres --auth-local=trust --auth-host=reject -E UTF8 --locale=C.UTF-8 >/dev/null
as_pg "$PGBIN/pg_ctl" -D "$PGDIR/db" status >/dev/null 2>&1 ||
  as_pg "$PGBIN/pg_ctl" -D "$PGDIR/db" -l "$PGDIR/log" -w \
    -o "-p $PORT -k $PGDIR -c listen_addresses=''" start >/dev/null
for db in cleanforget cleanforget_test; do
  "$PGBIN/psql" -h "$PGDIR" -p "$PORT" -U postgres -tAc \
    "select 1 from pg_database where datname='$db'" | grep -q 1 ||
    "$PGBIN/createdb" -h "$PGDIR" -p "$PORT" -U postgres -E UTF8 -T template0 --locale=C.UTF-8 "$db"
done
echo "postgres ready: host=$PGDIR port=$PORT"
