# AuthCore API

An authentication REST API built with FastAPI, async SQLAlchemy and PostgreSQL.

> **Status:** in development. Registration, email verification and login work.
> Token refresh, logout and account management follow.

## Run it locally

You need [uv](https://docs.astral.sh/uv/) and Docker.

```bash
cp .env.example .env
# Put a real secret in .env. This prints one:
python3 -c "import secrets; print(secrets.token_urlsafe(48))"

docker compose up -d --wait   # PostgreSQL and a test inbox
uv sync                       # create .venv and install locked dependencies
uv run alembic upgrade head   # create or update the tables
uv run uvicorn app.main:create_app --factory --reload
```

The API is at <http://127.0.0.1:8000/api/v1/health> and its documentation at
<http://127.0.0.1:8000/docs>. Emails are not delivered anywhere: read them in the test inbox at
<http://localhost:8025>.

## Change the database

Tables are only ever created and changed by migrations.

```bash
# After editing a model, generate a migration, then read it before running it
uv run alembic revision --autogenerate -m "add phone number"
uv run alembic upgrade head
uv run alembic downgrade -1   # undo the last one
```

## Check your changes

The tests need the development database to be running. They create and use a separate
database called `authcore_test`. Set `TEST_DATABASE_URL` if yours is somewhere else.

```bash
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest --cov
```
