default:
    @just --list

check:
    uv run ruff check .
    uv run ruff format --check .
    uv run mypy --strict .
    uv run pytest

fmt:
    uv run ruff format .
    uv run ruff check --fix .

test:
    uv run pytest

web:
    uv run traffic-light-web
