# FCAE build targets. Run from the repo root.
# Bronze, silver and gold run for clients with status: active in config/clients/.
PY ?= .venv/bin/python

.PHONY: setup data reference bronze silver gold step1 foodhub test clean-data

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

gold:       ## silver -> star schema
	$(PY) -m pipelines.gold.build

step1: data bronze

foodhub: data reference bronze silver gold

test:
	$(PY) -m pytest -q

clean-data: ## delete generated raw files and warehouses (local only)
	rm -rf data/raw data/warehouse
