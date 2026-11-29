PYTHON ?= python

.PHONY: check test lint fmt

check:
	$(PYTHON) scripts/check.py

test:
	$(PYTHON) -m pytest -q

lint:
	$(PYTHON) -m ruff check src tests scripts

fmt:
	$(PYTHON) -m ruff format src tests scripts
	$(PYTHON) -m ruff check --fix src tests scripts
