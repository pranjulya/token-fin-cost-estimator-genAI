# Makefile — dev workflow for the GenAI token cost estimator
.PHONY: help db-up db-down setup test test-unit test-integration test-db seed run migrate lint format typecheck coverage security-check demo precommit

PY := uv run python

# Load .env (copied from .env.example) and export it to every command, so
# APP_DATABASE_URL / TEST_DATABASE_URL / API keys apply to make setup, test, run.
ifneq (,$(wildcard .env))
include .env
export
endif

help:  ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

db-up:  ## Start only Postgres in Docker (localhost:5432) and wait until it is ready
	docker compose up -d --wait db

db-down:  ## Stop the Docker Postgres (data is kept in the pgdata volume)
	docker compose stop db

setup:  ## Install deps + create databases + run migrations + seed pricing
	uv sync
	uv run python scripts/create_databases.py
	uv run alembic upgrade head
	uv run python scripts/seed_pricing.py

test-db:  ## Create the dev and test databases if missing (idempotent, no psql needed)
	uv run python scripts/create_databases.py

test: test-db  ## Run the full test suite
	uv run pytest -p no:cacheprovider

test-unit:  ## Unit tests only
	uv run pytest tests/unit -p no:cacheprovider

test-integration: test-db  ## Integration tests (real Postgres)
	uv run pytest tests/integration -p no:cacheprovider

seed:  ## Load realistic OpenAI pricing
	uv run python scripts/seed_pricing.py

migrate:  ## Apply pending migrations
	uv run alembic upgrade head

revision:  ## Autogenerate a migration: make revision m="message"
	uv run alembic revision --autogenerate -m "$(m)"

run:  ## Start the dev server on :8000
	uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

lint:  ## Lint and format-check with ruff
	uv run ruff check src tests scripts
	uv run ruff format --check src tests scripts

format:  ## Auto-format with ruff
	uv run ruff format src tests scripts
	uv run ruff check --fix src tests scripts

typecheck:  ## Run mypy on src/
	uv run mypy src

coverage: test-db  ## Run tests with the coverage gate (>=80% on src/app)
	uv run pytest -p no:cacheprovider --cov=src/app --cov-report=term-missing --cov-fail-under=80

precommit:  ## Install pre-commit hooks (ruff + mypy + hygiene)
	uv run pre-commit install

security-check:  ## Dependency audit + committed-secret grep
	bash scripts/security_scan.sh

demo:  ## Run the Phase 22 portfolio demo (team budget = $10 walkthrough)
	uv run python scripts/demo.py
