# FCAE build targets. Run from the repo root.
PY ?= .venv/bin/python

.PHONY: setup data bronze step1 test clean-data

setup:  ## install dependencies into .venv (Python 3.12 via uv, else python3)
	@if command -v uv >/dev/null 2>&1; then \
		uv venv --python 3.12 .venv && uv pip install --python $(PY) -r requirements.txt; \
	else \
		python3 -m venv .venv && $(PY) -m pip install -r requirements.txt; \
	fi

data:   ## generate synthetic raw files for every client
	$(PY) -m data.synthetic.generator.run

bronze: ## load raw files into bronze (skips files already loaded)
	$(PY) -m pipelines.bronze.loader

step1: data bronze

test:
	$(PY) -m pytest -q

clean-data: ## delete generated raw files and the warehouse (local only)
	rm -rf data/raw data/warehouse
