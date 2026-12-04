# Developer entry points. CI runs the same commands (see .github/workflows/ci.yml).
PY ?= .venv/bin/python
CLAUDE ?= claude
PLUGIN := plugins/pragmatic-arch
# The POSIX launcher users run; PRAGMATIC_ARCH_PYTHON pins it to this checkout's interpreter.
PA := PRAGMATIC_ARCH_PYTHON=$(PY) sh $(PLUGIN)/scripts/pa

.PHONY: help lint typecheck test cov doctor hooks-smoke evals validate validate-strict adr-lint ci

help:  ## List targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-16s %s\n", $$1, $$2}'

lint:  ## Ruff lint + format check
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .

typecheck:  ## mypy --strict on the plugin package
	$(PY) -m mypy

test:  ## Fast test suite (unit, property, behaviour, integration)
	$(PY) -m pytest -q -m "not slow"

cov:  ## Full suite with the 100% line+branch coverage gate
	$(PY) -m pytest -q --cov --cov-report=term-missing

doctor:  ## Plugin self health check through the real launcher
	$(PA) doctor --plugin-root $(PLUGIN)

hooks-smoke:  ## Real launcher: empty stdin fails open; every event honours the hook contract
	@out="$$($(PA) hook session-start </dev/null)" && test -z "$$out" && echo "empty stdin: ok"
	PRAGMATIC_ARCH_PYTHON=$(PY) $(PY) .github/scripts/hook_smoke.py

evals:  ## Deterministic evals against example projects (precision/recall gates)
	$(PY) -m pytest -q evals

adr-lint:  ## Lint this project's own decision log
	$(PA) adr lint --dir docs/architecture-decision-log

validate:  ## Claude Code's own plugin + marketplace validator
	$(CLAUDE) plugin validate .
	$(CLAUDE) plugin validate $(PLUGIN)

validate-strict:  ## Validator with warnings as errors (what CI runs)
	$(CLAUDE) plugin validate . --strict
	$(CLAUDE) plugin validate $(PLUGIN) --strict

ci: lint typecheck cov doctor hooks-smoke adr-lint evals  ## Everything CI runs (minus the OS matrix)
