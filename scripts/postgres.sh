#!/usr/bin/env bash
# Start (creating on first run) a private PostgreSQL 16 cluster on a unix socket.
# Usage: postgres.sh [start|stop]
set -euo pipefail
PGBIN=${PGBIN:-/usr/lib/postgresql/16/bin}
PGDIR=${CF_PGDIR:-/home/user/pgdata}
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
