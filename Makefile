# FCAE build targets. Run from the repo root.
# Bronze, silver and gold run for clients with status: active in config/clients/.
PY ?= .venv/bin/python

.PHONY: approval setup data reference reference-market bronze silver gold step1 foodhub semantic-setup semantic superset-setup superset-cube superset-dashboard superset-atlas superset-summary superset-radius superset-industry superset-expansion superset-growth superset-check superset-reports superset-embed superset website-setup website website-check site site-preview up down test clean-data ask hosted lock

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

reference-market: ## download the public market data for Industry Analysis and Expansion (once; --force to refresh)
	$(PY) -m pipelines.reference.market

bronze:     ## raw -> one combined bronze table per active client (skips files already loaded)
	$(PY) -m pipelines.bronze.loader

silver:     ## bronze -> data quality checks -> one silver table
	$(PY) -m pipelines.silver.build

gold:       ## silver -> star schema + Atlas views, exported to Parquet for the semantic model
	$(PY) -m pipelines.gold.build

semantic-setup: ## install Cube (Node.js) and create semantic/.env with a random secret
	cd semantic && npm ci --no-audit --no-fund
	@test -f semantic/.env || sed -e "s/^CUBEJS_API_SECRET=.*/CUBEJS_API_SECRET=$$(openssl rand -hex 32)/" \
		-e "s/^CUBEJS_SQL_PASSWORD=.*/CUBEJS_SQL_PASSWORD=$$(openssl rand -hex 16)/" semantic/.env.example > semantic/.env

semantic:   ## run the semantic model (Cube) on the gold Parquet files: http://localhost:4000
	cd semantic && npx cubejs-server

superset-setup: ## install Superset in its own venv; create .env (random secret + admin password) and its metadata db
	cd $(SUPERSET_DIR) && uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt -c constraints-6.1.0.txt
	@cd $(SUPERSET_DIR) && test -f .env || .venv/bin/python -c "import secrets; open('.env','w').write('SUPERSET_SECRET_KEY=' + secrets.token_urlsafe(48) + '\nSUPERSET_ADMIN_USER=admin\nSUPERSET_ADMIN_PASSWORD=' + secrets.token_urlsafe(12) + '\nGUEST_TOKEN_JWT_SECRET=' + secrets.token_urlsafe(48) + '\n')"
	cd $(SUPERSET_DIR) && mkdir -p superset_home && $(SUPERSET_ENV) && .venv/bin/superset db upgrade && \
		.venv/bin/superset fab create-admin --username $$SUPERSET_ADMIN_USER --firstname FCAE --lastname Admin --email admin@example.com --password $$SUPERSET_ADMIN_PASSWORD && \
		.venv/bin/superset init

superset-cube: ## register the Cube SQL API (semantic/.env) as the "FCAE Cube" database in Superset
	@set -a && . semantic/.env && set +a && cd $(SUPERSET_DIR) && $(SUPERSET_ENV) && \
		.venv/bin/superset set-database-uri -d "FCAE Cube" \
		-u "postgresql+psycopg2://$$CUBEJS_SQL_USER:$$CUBEJS_SQL_PASSWORD@127.0.0.1:$$CUBEJS_PG_SQL_PORT/cube" >/dev/null && \
		echo 'Superset database "FCAE Cube" -> Cube SQL API on 127.0.0.1:'$$CUBEJS_PG_SQL_PORT

superset-dashboard: ## build the "Data Foundation Summary" dashboard in Superset from code (Superset + Cube running)
	cd $(SUPERSET_DIR) && $(SUPERSET_ENV) && .venv/bin/python build_dashboard.py

superset-atlas: ## build the "Customer Atlas: where customers are" dashboard (map, top 10)
	cd $(SUPERSET_DIR) && $(SUPERSET_ENV) && .venv/bin/python build_atlas_geography.py

superset-summary: ## build the "Customer Atlas: summary" dashboard (customers, status, segment, buying pattern)
	cd $(SUPERSET_DIR) && $(SUPERSET_ENV) && .venv/bin/python build_atlas_summary.py

superset-radius: ## build the "Customer Atlas: operating radius" dashboard (distances, density rings, reach)
	cd $(SUPERSET_DIR) && $(SUPERSET_ENV) && .venv/bin/python build_atlas_radius.py

superset-industry: ## build the four "Industry Analysis" dashboards (competitors, standard, share, penetration)
	cd $(SUPERSET_DIR) && $(SUPERSET_ENV) && .venv/bin/python build_industry.py

superset-expansion: ## build the two "Expansion Blueprint" dashboards (goal and cities, 5-year path)
	cd $(SUPERSET_DIR) && $(SUPERSET_ENV) && .venv/bin/python build_expansion.py

superset-growth: ## build the personas, cross-selling and partners dashboards
	cd $(SUPERSET_DIR) && $(SUPERSET_ENV) && .venv/bin/python build_growth.py

superset-check: ## run every chart of every dashboard with each value of each filter (Superset + Cube running)
	cd $(SUPERSET_DIR) && $(SUPERSET_ENV) && .venv/bin/python check_dashboards.py

website-check: ## in a browser: every page, link, button, chart and filter of the local site (make up) and the public copy (make site-preview)
	node scripts/check_website.mjs http://localhost:3000/ --local
	node scripts/check_website.mjs http://localhost:3001/

superset-reports: superset-dashboard superset-summary superset-atlas superset-radius superset-industry superset-expansion superset-growth ## build every website dashboard

superset-embed: ## once: create the read-only "FCAE Embedded" role that website guest tokens use
	cd $(SUPERSET_DIR) && $(SUPERSET_ENV) && .venv/bin/python setup_embed.py

superset:   ## run Superset on this machine only: http://localhost:8088 (login in reporting/superset/.env)
	cd $(SUPERSET_DIR) && $(SUPERSET_ENV) && .venv/bin/superset run -h 127.0.0.1 -p 8088 --with-threads

website-setup: ## once: install the Superset embedding library for the website
	cd website && npm ci --no-audit --no-fund

website:    ## run the website on this machine: http://localhost:3000 (needs Cube and Superset running)
	set -a && . $(SUPERSET_DIR)/.env && set +a && $(PY) -m website.server

site:       ## build the public website (static, for GitHub Pages) into site/ (needs Cube running: make semantic)
	$(PY) -m website.static_site

site-preview: ## build the public website for this computer and open it: http://localhost:3001
	$(PY) -m website.static_site --base / --out .run/site-preview
	@echo "Preview: http://localhost:3001 (Ctrl+C to stop)"
	$(PY) -m http.server 3001 --bind 127.0.0.1 --directory .run/site-preview

up:         ## start Cube, Superset and the website, then open http://localhost:3000
	@scripts/up.sh

down:       ## stop the website, Superset and Cube
	@scripts/down.sh

ask:        ## ask the Growth Analyst agent (needs GEMINI_API_KEY): make ask Q="Where should I grow next?"
	@$(PY) -m ai.growth_analyst "$$Q"

approval:   ## check a strategic approval form and list the settings to change: make approval FILE=~/Downloads/demo_foodhub-decisions.yaml
	$(PY) -m pipelines.approval "$(FILE)"

hosted:     ## run the hosted Growth Analyst here: http://127.0.0.1:8080 (needs GEMINI_API_KEY; see step-06)
	$(PY) -m website.hosted

lock:       ## refresh requirements.lock (what the Docker image installs) after changing requirements.txt
	uv pip compile requirements.txt --universal --quiet --no-annotate --python-version 3.12 --generate-hashes --no-header -o requirements.lock

step1: data bronze

foodhub: data reference bronze silver gold

test:
	$(PY) -m pytest -q

clean-data: ## delete generated raw files and warehouses (local only)
	rm -rf data/raw data/warehouse
