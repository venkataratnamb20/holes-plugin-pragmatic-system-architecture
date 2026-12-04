# Developer entry points. CI runs `make ci`.
PY ?= .venv/bin/python
PLUGIN := plugins/pragmatic-arch

.PHONY: help lint typecheck test cov validate doctor evals ci

help:  ## List targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

lint:  ## Ruff lint + format check
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .

typecheck:  ## mypy --strict on the plugin package
	$(PY) -m mypy

test:  ## Fast test suite (unit, property, behaviour, integration)
	$(PY) -m pytest -q -m "not slow"

cov:  ## Full suite with the 100% line+branch coverage gate
	$(PY) -m pytest -q --cov --cov-report=term-missing

validate:  ## Claude Code's own plugin + marketplace validator
	claude plugin validate .
	claude plugin validate $(PLUGIN)

doctor:  ## Plugin self health check
	$(PY) $(PLUGIN)/scripts/pa.py doctor --plugin-root $(PLUGIN)

evals:  ## Deterministic evals against example projects (precision/recall gates)
	$(PY) -m pytest -q evals

ci: lint typecheck cov doctor evals  ## Everything CI runs
