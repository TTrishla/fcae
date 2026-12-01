# FCAE build targets. Run from the repo root.
# Bronze, silver and gold run for clients with status: active in config/clients/.
PY ?= .venv/bin/python

.PHONY: setup data reference bronze silver gold step1 foodhub semantic-setup semantic superset-setup superset test clean-data

SUPERSET_DIR := reporting/superset
SUPERSET_ENV := set -a && . ./.env && set +a && export SUPERSET_CONFIG_PATH=$$PWD/superset_config.py FLASK_APP=superset

setup:      ## install dependencies into .venv (Python 3.12 via uv, else python3)
	@if command -v uv >/dev/null 2>&1; then \
		uv venv --python 3.12 .venv && uv pip install --python $(PY) -r requirements.txt; \
	else \
		python3 -m venv .venv && $(PY) -m pip install -r requirements.txt; \
	fi

data:       ## generate synthetic raw files for every client
	$(PY) -m data.synthetic.generator.run

reference:  ## download Census zip code center points (once)
	$(PY) -m pipelines.reference.zip_centroids

bronze:     ## raw -> one combined bronze table per active client (skips files already loaded)
	$(PY) -m pipelines.bronze.loader

silver:     ## bronze -> data quality checks -> one silver table
	$(PY) -m pipelines.silver.build

gold:       ## silver -> star schema + Atlas views, exported to Parquet for the semantic model
	$(PY) -m pipelines.gold.build

semantic-setup: ## install Cube (Node.js) and create semantic/.env with a random secret
	cd semantic && npm ci --no-audit --no-fund
	@test -f semantic/.env || sed "s/^CUBEJS_API_SECRET=.*/CUBEJS_API_SECRET=$$(openssl rand -hex 32)/" semantic/.env.example > semantic/.env

semantic:   ## run the semantic model (Cube) on the gold Parquet files: http://localhost:4000
	cd semantic && npx cubejs-server

superset-setup: ## install Superset in its own venv; create .env (random secret + admin password) and its metadata db
	cd $(SUPERSET_DIR) && uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt -c constraints-6.1.0.txt
	@cd $(SUPERSET_DIR) && test -f .env || .venv/bin/python -c "import secrets; open('.env','w').write('SUPERSET_SECRET_KEY=' + secrets.token_urlsafe(48) + '\nSUPERSET_ADMIN_USER=admin\nSUPERSET_ADMIN_PASSWORD=' + secrets.token_urlsafe(12) + '\n')"
	cd $(SUPERSET_DIR) && mkdir -p superset_home && $(SUPERSET_ENV) && .venv/bin/superset db upgrade && \
		.venv/bin/superset fab create-admin --username $$SUPERSET_ADMIN_USER --firstname FCAE --lastname Admin --email admin@example.com --password $$SUPERSET_ADMIN_PASSWORD && \
		.venv/bin/superset init

superset:   ## run Superset on this machine only: http://localhost:8088 (login in reporting/superset/.env)
	cd $(SUPERSET_DIR) && $(SUPERSET_ENV) && .venv/bin/superset run -h 127.0.0.1 -p 8088 --with-threads

step1: data bronze

foodhub: data reference bronze silver gold

test:
	$(PY) -m pytest -q

clean-data: ## delete generated raw files and warehouses (local only)
	rm -rf data/raw data/warehouse
