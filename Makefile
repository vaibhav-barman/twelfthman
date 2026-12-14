PY ?= .venv/bin/python

.PHONY: test lint typecheck eval eval-offline ci-eval calibrate openapi types

test:
	$(PY) -m pytest backend/tests evals/tests -q

lint:
	$(PY) -m ruff check .

typecheck:
	$(PY) -m mypy

# Live: real providers for system under test + judge. By hand only, never CI.
eval:
	$(PY) -m evals.run --mode live

eval-offline:
	$(PY) -m evals.run --mode offline

# CI: fresh offline run into a temp dir (committed baselines stay untouched), then gate.
ci-eval:
	d=$$(mktemp -d) && $(PY) -m evals.run --mode offline --out "$$d" && \
	$(PY) -m evals.check_baseline --current "$$(ls "$$d"/*-offline.json | tail -1)"

calibrate:
	$(PY) -m evals.calibrate

# Regenerate docs/openapi.json from the app, then the frontend types from it.
openapi:
	$(PY) -m backend.openapi_dump

types:
	npm --prefix frontend run gen:types
