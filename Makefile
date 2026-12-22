.PHONY: install lint format test eval run-api run-cli run-adk docker-build

install:
	uv sync --extra dev

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff format .
	uv run ruff check --fix .

test:
	uv run pytest --cov=app --cov-report=term-missing

eval:
	uv run python eval/run_eval.py

run-api:
	uv run uvicorn app.server:api --reload --host 0.0.0.0 --port 8080

run-cli:
	uv run ticket-agent-cli

run-adk:
	uv run adk web .

docker-build:
	docker build --tag it-ticket-triage-agent:local .
