RUN := uv run --locked

.PHONY: install run lint format format-check types test test-cov mutation check pre-commit-install

install:
	uv sync --locked

run:
	$(RUN) python run.py

lint:
	$(RUN) ruff check .

format:
	$(RUN) ruff check --fix .
	$(RUN) ruff format .

format-check:
	$(RUN) ruff format --check .

types:
	$(RUN) mypy

test:
	$(RUN) pytest -q

test-cov:
	$(RUN) pytest --cov=entzun --cov-report=term-missing

mutation:
	$(RUN) mutmut run
	test -z "$$($(RUN) mutmut results)"

check: lint format-check types test

pre-commit-install:
	$(RUN) pre-commit install
