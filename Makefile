PY := .venv/bin/python

.PHONY: setup test estimate run replay metrics run-all

setup: .venv/.installed

.venv/.installed: requirements.txt
	python3.12 -m venv .venv
	.venv/bin/pip install -q -r requirements.txt
	touch $@

test: setup
	$(PY) -m pytest -q

estimate: setup
	$(PY) -m zthil.cost

# make run RUN_ID=<id> resumes a run; YES=1 skips the over-budget confirmation
run: setup
	$(PY) -m zthil.runner $(if $(RUN_ID),--run-id $(RUN_ID)) $(if $(YES),--yes)

replay: setup
	$(PY) -m zthil.replay $(RUN_ID)

metrics: setup
	$(PY) -m zthil.metrics $(RUN_ID)

run-all: test run replay metrics
