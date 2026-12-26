# AuthCore API

An authentication REST API built with FastAPI, async SQLAlchemy, PostgreSQL and Redis.

> **Status:** in development. All endpoints work and the Docker image is ready. The final
> documentation follows.

## Try it

You need Docker.

```bash
cp .env.example .env
# Put a real secret in .env as JWT_SECRET_KEY. This prints one:
python3 -c "import secrets; print(secrets.token_urlsafe(48))"

docker compose up --build -d --wait
```

This starts PostgreSQL, Redis, a test inbox and the API, and creates the tables. The
documentation is at <http://127.0.0.1:8000/docs>. Emails are not delivered anywhere: read them
in the test inbox at <http://localhost:8025>.

`docker compose down` stops everything and keeps the data.

## Work on the code

You also need [uv](https://docs.astral.sh/uv/). Run only the other services in Docker, and the
API on your machine, where it restarts after every change:

```bash
docker compose stop api              # if it is running, it occupies the same port
docker compose up -d --wait db redis mailpit
uv sync                              # create .venv and install locked dependencies
uv run alembic upgrade head          # create or update the tables
uv run uvicorn app.main:create_app --factory --reload
```

## Create the first admin

Nobody can become an admin through the API alone. Register and verify the account, then run:

```bash
uv run python -m app.promote_admin ana@example.com
# or, when the API runs in Docker:
docker compose exec api python -m app.promote_admin ana@example.com
```

That admin can then change the roles of others with `PATCH /api/v1/admin/users/{id}/role`.

## Deploy it

The image works on any platform that runs containers. `docker-compose.yml` is for development
only: it has example passwords and a test inbox.

1. Build the image with `docker build -t authcore-api .` and push it to your registry.
2. Set the variables from [`.env.example`](.env.example) on the platform, with
   `ENVIRONMENT=production`. The API then refuses to start with development settings, such as
   links without HTTPS or emails without encryption. The mail server must support STARTTLS,
   usually on port 587.
3. Before each new version starts, run `alembic upgrade head` once in the new image.
4. Start the image. It listens on port 8000 and expects a proxy in front that handles HTTPS.
   For more capacity, start more containers.
5. Once a day, run `python -m app.cleanup` in the image to delete expired sessions and tokens.

Use `/api/v1/health` to decide whether a container should receive requests. Do not use it to
restart containers: it fails when the database is down, and a restart does not fix that.

### Behind a proxy

Login and similar endpoints are limited per IP address. Behind a load balancer, every request
seems to come from the balancer, so all users would share one limit. Set
`FORWARDED_ALLOW_IPS` to the address of your proxy, for example `10.0.0.5`. Uvicorn then takes
the real address from `X-Forwarded-For`.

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

The tests need `db` and `redis` from Docker Compose. They create and use a separate
database called `authcore_test`. Set `TEST_DATABASE_URL` and `TEST_REDIS_URL` if yours are
somewhere else.

```bash
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest --cov             # also fails below 95% coverage
```

To check the running containers from the outside, with real HTTP and a real email:

```bash
docker compose up --build -d --wait
uv run python scripts/smoke_test.py
```
