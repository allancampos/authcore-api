# AuthCore API

[![CI](https://github.com/allancampos/authcore-api/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/allancampos/authcore-api/actions/workflows/ci.yml)

A REST API for user accounts: registration, login, sessions, password reset and roles. It is
built with FastAPI, async SQLAlchemy, PostgreSQL and Redis.

The focus is on what usually goes wrong in authentication: logging out that does not really
log out, stolen refresh tokens, replies that reveal who has an account, and requests that
arrive at the same moment.

## Features

- **Accounts:** registration with email verification, profile, password change, password reset
  and deletion.
- **Sessions:** access tokens that last 15 minutes and refresh tokens that work once. Using a
  refresh token twice ends the session, because one of the two users may be a thief.
- **Real logout:** the access token stops working at once, not when it expires.
- **Roles:** users and admins. A role change takes effect on the next request.
- **Protection:** Argon2id password hashes, rate limits per address and per account, and the
  same reply whether or not an account exists.
- **Operations:** a Docker image without root rights, migrations, a health check, and settings
  that are checked at startup.

## Technology

| Purpose | Choice |
| --- | --- |
| Language | Python 3.12 or later; the image uses 3.14 |
| Web framework | FastAPI with Pydantic v2 |
| Database | PostgreSQL 18, SQLAlchemy 2 (async) with asyncpg, Alembic |
| Rate limits | Redis 8 with `limits` |
| Security | PyJWT, argon2-cffi |
| Tests | pytest and HTTPX, against a real PostgreSQL and Redis |
| Quality | Ruff, mypy in strict mode, GitHub Actions |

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

## Example requests

Create an account. The reply is the same if the address already has one.

```bash
curl -X POST http://127.0.0.1:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email": "ana@example.com", "password": "correct horse battery staple", "full_name": "Ana"}'
```

```json
{"message": "Check your inbox to finish signing up."}
```

Open the email at <http://localhost:8025>, copy the token from the link, and confirm the address:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/auth/verify-email \
  -H "Content-Type: application/json" -d '{"token": "TOKEN_FROM_THE_EMAIL"}'
```

Log in:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email": "ana@example.com", "password": "correct horse battery staple"}'
```

```json
{"access_token": "eyJ...", "refresh_token": "u3Fq...", "token_type": "bearer", "expires_in": 900}
```

Use the access token:

```bash
curl http://127.0.0.1:8000/api/v1/users/me -H "Authorization: Bearer ACCESS_TOKEN"
```

Before it expires, exchange the refresh token for a new pair. The old one stops working:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/auth/refresh \
  -H "Content-Type: application/json" -d '{"refresh_token": "REFRESH_TOKEN"}'
```

## Endpoints

All paths start with `/api/v1`. The complete reference is at `/docs` while the API is running.

| Method and path | Purpose | Needs |
| --- | --- | --- |
| `POST /auth/register` | Create an account, or send the verification email again | |
| `POST /auth/verify-email` | Confirm the email address | Emailed token |
| `POST /auth/login` | Start a session | |
| `POST /auth/refresh` | Get new tokens | Refresh token |
| `POST /auth/logout` | End the session | Refresh token |
| `POST /auth/forgot-password` | Ask for a reset email | |
| `POST /auth/reset-password` | Set a new password and log out everywhere | Emailed token |
| `GET /users/me` | Show your account | Access token |
| `PATCH /users/me` | Change your name | Access token |
| `POST /users/me/change-password` | Change your password and log out everywhere | Access token, password |
| `DELETE /users/me` | Delete your account | Access token, password |
| `GET /admin/users` | List users | Admin |
| `PATCH /admin/users/{id}/role` | Change a role | Admin |
| `GET /health` | Check that the API reaches its database | |

Every error has the same format ([RFC 9457](https://www.rfc-editor.org/rfc/rfc9457)) and a
stable `code` that a program can compare:

```json
{
  "type": "about:blank",
  "title": "Unauthorized",
  "status": 401,
  "code": "invalid_credentials",
  "detail": "The email or password is wrong, or the email is not verified yet."
}
```

## Architecture

Each layer only calls the one below it.

```mermaid
flowchart LR
    Client --> Routes["Routes<br/>app/api"]
    Routes --> Services["Services<br/>app/services"]
    Services --> Repositories["Repositories<br/>app/repositories"]
    Repositories --> PostgreSQL[(PostgreSQL)]
    Routes -->|rate limits| Redis[(Redis)]
    Routes -->|after the reply| Mail[Mail server]
```

- **Routes** translate between HTTP and Python. They contain no business rules.
- **Services** contain the rules and decide when to commit. They know nothing about HTTP.
- **Repositories** contain every query. They never commit.
- **Schemas** (`app/schemas`) define what a request may contain and what a reply shows.
- **Models** (`app/models`) define the tables.

Four tables hold the data. Deleting a user deletes everything below it.

```mermaid
erDiagram
    users ||--o{ auth_sessions : "logs in"
    auth_sessions ||--o{ refresh_tokens : "is renewed by"
    users ||--o{ one_time_tokens : "receives by email"
```

A login creates a row in `auth_sessions`, and the access token names that row. Every request
checks that the session is still active. This costs one query, and it is what makes logout
immediate.

## Security

[docs/security.md](docs/security.md) explains the decisions, the rate limits and the known
limits of this project.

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

## Settings

The API reads environment variables, or a `.env` file during development. It does not start if
one is missing or wrong.

| Variable | Default | Purpose |
| --- | --- | --- |
| `ENVIRONMENT` | `development` | `production` refuses unsafe settings |
| `DATABASE_URL` | required | Must start with `postgresql+asyncpg://` |
| `REDIS_URL` | required | Counts requests for the rate limits |
| `JWT_SECRET_KEY` | required | Signs access tokens; at least 32 characters |
| `CORS_ORIGINS` | `[]` | Websites that may call the API, as a JSON list |
| `FRONTEND_URL` | `http://localhost:3000` | Where the links in emails point |
| `EMAIL_FROM` | `AuthCore <no-reply@example.com>` | Sender of the emails |
| `SMTP_HOST`, `SMTP_PORT` | `127.0.0.1`, `1025` | Mail server |
| `SMTP_USERNAME`, `SMTP_PASSWORD` | none | Login for the mail server |
| `SMTP_STARTTLS` | `true` | Encrypts the connection to the mail server |

`FRONTEND_URL`, `EMAIL_FROM` and `SMTP_HOST` have no default in production. The `POSTGRES_*`
variables in `.env.example` are for Docker Compose only.

## Create the first admin

Nobody can become an admin through the API alone. Register and verify the account, then run:

```bash
uv run python -m app.promote_admin ana@example.com
# or, when the API runs in Docker:
docker compose exec api python -m app.promote_admin ana@example.com
```

That admin can then change the roles of others with `PATCH /api/v1/admin/users/{id}/role`.

## Change the database

Tables are only ever created and changed by migrations.

```bash
# After editing a model, generate a migration, then read it before running it
uv run alembic revision --autogenerate -m "add phone number"
uv run alembic upgrade head
uv run alembic downgrade -1   # undo the last one
```

## Run the tests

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
