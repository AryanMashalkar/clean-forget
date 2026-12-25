# Machine-specific settings (export MEKO_TOKEN_FILE=..., CF_PGDIR=...) can go in local.mk, not committed.
-include local.mk
PY := .venv/bin/python

setup: .venv/.ok
	scripts/meko.sh
	scripts/postgres.sh start

.venv/.ok: requirements.txt
	python3 -m venv .venv
	.venv/bin/pip install -q -r requirements.txt
	touch $@

demo: setup
	$(PY) -m cleanforget.demo

test: setup
	$(PY) -m pytest -q

bench: setup
	$(PY) -m cleanforget.bench

serve: setup
	$(PY) -m uvicorn cleanforget.api:create_app --factory --host 127.0.0.1 --port $${CF_PORT:-8099}

web/node_modules/.ok: web/package.json web/package-lock.json
	cd web && npm ci --no-audit --no-fund
	touch $@

web/dist/index.html: web/node_modules/.ok web/index.html web/vite.config.js $(shell find web/src -type f)
	cd web && npm run build

web: setup web/dist/index.html
	$(PY) -m cleanforget.web

# What works against whatever Meko and model the environment points at. Needs no PostgreSQL.
cloud-check: .venv/.ok
	$(PY) -m cleanforget.cloudcheck

stop:
	scripts/meko.sh stop
	scripts/postgres.sh stop

.PHONY: setup demo test bench serve web cloud-check stop
