#!/usr/bin/env bash
# Start the local open-source Meko unless it already answers.
set -euo pipefail
URL=${MEKO_URL:-http://127.0.0.1:7777}
if curl -sf --noproxy '*' -m 3 "$URL/healthz" >/dev/null; then echo "meko ready: $URL"; exit 0; fi
MEKO_HOME=${MEKO_HOME:-/home/user/mekohome}
MEKO_BIN=${MEKO_BIN:-/home/user/yugabyte/meko/src/meko/bin/meko}
CA=/root/.ccr/ca-bundle.crt
if [ -f "$CA" ]; then export NODE_EXTRA_CA_CERTS="$CA" NODE_USE_ENV_PROXY=1; fi
HOME="$MEKO_HOME" "$MEKO_BIN" start
