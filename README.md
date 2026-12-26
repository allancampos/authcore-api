# AuthCore API

An authentication REST API built with FastAPI, async SQLAlchemy, PostgreSQL and Redis.

> **Status:** in development. Registration, email verification, login, token refresh, logout,
> password reset, account management and admin endpoints work. Deployment follows.

## Run it locally

You need [uv](https://docs.astral.sh/uv/) and Docker.

```bash
cp .env.example .env
# Put a real secret in .env. This prints one:
python3 -c "import secrets; print(secrets.token_urlsafe(48))"

docker compose up -d --wait   # PostgreSQL, Redis and a test inbox
uv sync                       # create .venv and install locked dependencies
uv run alembic upgrade head   # create or update the tables
uv run uvicorn app.main:create_app --factory --reload
```

The API is at <http://127.0.0.1:8000/api/v1/health> and its documentation at
<http://127.0.0.1:8000/docs>. Emails are not delivered anywhere: read them in the test inbox at
<http://localhost:8025>.

## Create the first admin

Nobody can become an admin through the API alone. Register and verify the account, then run:

```bash
uv run python -m app.promote_admin ana@example.com
```

That admin can then change the roles of others with `PATCH /api/v1/admin/users/{id}/role`.

## Behind a proxy

Login and similar endpoints are limited per IP address. Behind a load balancer, every request
seems to come from the balancer, so all users would share one limit. Tell Uvicorn which
address to trust, and it takes the real one from `X-Forwarded-For`:

```bash
uv run uvicorn app.main:create_app --factory --forwarded-allow-ips 10.0.0.5
```

Never use `*` there unless clients cannot reach the API except through the proxy. Otherwise
anyone can invent an address and avoid the limits.

## Change the database

Tables are only ever created and changed by migrations.

```bash
# After editing a model, generate a migration, then read it before running it
uv run alembic revision --autogenerate -m "add phone number"
uv run alembic upgrade head
uv run alembic downgrade -1   # undo the last one
```

## Check your changes

The tests need the development database and Redis to be running. They create and use a separate
database called `authcore_test`. Set `TEST_DATABASE_URL` and
`TEST_REDIS_URL` if yours are somewhere else.

```bash
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest --cov             # also fails below 95% coverage
```
