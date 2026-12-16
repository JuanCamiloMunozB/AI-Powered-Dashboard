.RECIPEPREFIX := >
.PHONY: dev test lint fmt check freeze verify-frozen check-gemini evals

dev:
> uv run uvicorn app.main:app --reload --port 8000

test: verify-frozen
> uv run pytest -q

lint:
> uv run ruff check . && uv run ruff format --check .

fmt:
> uv run ruff check --fix . && uv run ruff format .

check: lint test

freeze:
> bash scripts/freeze.sh

verify-frozen:
> bash scripts/verify_frozen.sh

check-gemini:
> uv run python -m scripts.check_gemini

evals:
> uv run python -m evals.run
