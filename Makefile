PY ?= .venv/bin/python

.PHONY: test lint typecheck eval eval-offline calibrate openapi types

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

calibrate:
	$(PY) -m evals.calibrate

# Regenerate docs/openapi.json from the app, then the frontend types from it.
openapi:
	$(PY) -m backend.openapi_dump

types:
	npm --prefix frontend run gen:types
