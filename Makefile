PY ?= .venv/bin/python

.PHONY: test eval eval-offline calibrate

test:
	$(PY) -m pytest backend/tests evals/tests -q

# Live: real providers for system under test + judge. By hand only, never CI.
eval:
	$(PY) -m evals.run --mode live

eval-offline:
	$(PY) -m evals.run --mode offline

calibrate:
	$(PY) -m evals.calibrate
