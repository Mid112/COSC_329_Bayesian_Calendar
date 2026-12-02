.PHONY: install web demo test check

install:
	python3 -m venv .venv
	.venv/bin/python -m pip install '.[dev]'

web:
	.venv/bin/python -m study_planner web

demo:
	.venv/bin/python -m study_planner demo

test:
	.venv/bin/python -m pytest -q --cov=study_planner --cov-report=term-missing

check:
	.venv/bin/ruff check .
	.venv/bin/ruff format --check .
