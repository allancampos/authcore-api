# AuthCore API

An authentication REST API built with FastAPI, async SQLAlchemy and PostgreSQL.

> **Status:** in development. The project skeleton is in place; authentication features follow.

## Run it locally

You need [uv](https://docs.astral.sh/uv/) and Docker.

```bash
cp .env.example .env
# Put a real secret in .env. This prints one:
python3 -c "import secrets; print(secrets.token_urlsafe(48))"

docker compose up -d --wait   # development PostgreSQL
uv sync                       # create .venv and install locked dependencies
uv run uvicorn app.main:create_app --factory --reload
```

The API is at <http://127.0.0.1:8000/api/v1/health> and its documentation at
<http://127.0.0.1:8000/docs>.

## Check your changes

```bash
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest --cov
```
