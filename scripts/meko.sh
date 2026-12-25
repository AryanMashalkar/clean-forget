#!/usr/bin/env bash
# Make a local open-source Meko answer on $MEKO_URL: use a running one, or an installed one
# (MEKO_BIN, or `meko` on PATH), or else build the pinned source under .local/ (git, Go 1.26+,
# Node 22.13+, npm and a C compiler; a few minutes the first time).
# Usage: meko.sh [start|stop]
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
URL=${MEKO_URL:-http://127.0.0.1:7777}
export MEKO_HOME_DIR=${MEKO_HOME:-$ROOT/.local/mekohome}
SRC=${MEKO_SRC:-$ROOT/.local/meko-src}
REF=${MEKO_REF:-073f3bb88f9d5321cc33baf302eb79e0045c0c16} # the revision this project was tested with
TOKEN=${MEKO_TOKEN_FILE:-$MEKO_HOME_DIR/.meko/client.token}
PID=$MEKO_HOME_DIR/serve.pid

if [ "${1:-start}" = stop ]; then
  if [ -f "$PID" ]; then kill "$(cat "$PID")" 2>/dev/null || true; rm -f "$PID"; echo "meko stopped"; fi
  exit 0
fi

healthy() { curl -sf --noproxy '*' -m 3 "$URL/healthz" >/dev/null; }
if healthy; then
  [ -r "$TOKEN" ] || { echo "Meko answers at $URL but there is no token at $TOKEN: set MEKO_TOKEN_FILE (meko token prints it)" >&2; exit 1; }
  echo "meko ready: $URL"
  exit 0
fi

BIN=${MEKO_BIN:-}
[ -n "$BIN" ] || BIN=$(command -v meko || true)
if [ -z "$BIN" ]; then
  BIN=$SRC/src/meko/bin/meko
  if [ ! -x "$BIN" ] || [ ! -f "$SRC/src/meko/context_engine/dist/main.js" ]; then
    for tool in git go node npm cc; do
      command -v $tool >/dev/null || { echo "building Meko needs $tool (or install Meko and set MEKO_BIN)" >&2; exit 1; }
    done
    echo "building Meko $REF in $SRC"
    git init -q "$SRC"
    git -C "$SRC" fetch -q --depth 1 https://github.com/yugabyte/meko "$REF"
    git -C "$SRC" checkout -q FETCH_HEAD
    make -C "$SRC/src/meko" build context_engine
  fi
fi

# Behind a proxy with its own CA, Node needs telling (the context engine downloads its models once).
CA=${NODE_EXTRA_CA_CERTS:-/root/.ccr/ca-bundle.crt}
if [ -f "$CA" ]; then export NODE_EXTRA_CA_CERTS="$CA"; fi
if [ -n "${HTTPS_PROXY:-}" ]; then export NODE_USE_ENV_PROXY=1; fi

mkdir -p "$MEKO_HOME_DIR"
PORT=${URL##*:}
# A plain foreground server in the background: no login service, nothing outside MEKO_HOME_DIR.
HOME="$MEKO_HOME_DIR" MEKO_HOME="$MEKO_HOME_DIR/.meko" MEKO_PORT="${PORT%%/*}" MEKO_CALL_HOME=false \
  nohup "$BIN" serve >"$MEKO_HOME_DIR/serve.log" 2>&1 &
echo $! >"$PID"
for _ in $(seq 600); do
  if healthy && [ -r "$TOKEN" ]; then echo "meko ready: $URL"; exit 0; fi
  kill -0 "$(cat "$PID")" 2>/dev/null || break
  sleep 1
done
echo "Meko did not start; see $MEKO_HOME_DIR/serve.log" >&2
tail -n 20 "$MEKO_HOME_DIR/serve.log" >&2
exit 1
