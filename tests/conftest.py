import asyncio
import os
import re
import uuid
from collections.abc import AsyncIterator, Iterator

import pytest
from alembic import command
from alembic.config import Config
from argon2 import PasswordHasher
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import PostgresDsn, RedisDsn, SecretStr
from sqlalchemy import NullPool, make_url, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core import security
from app.core.config import Settings
from app.core.email import Email
from app.core.rate_limit import RateLimiter
from app.main import create_app
from tests.helpers import register, verify

# The default matches the development database in .env.example.
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://authcore:local-development-only@127.0.0.1:5432/authcore_test",
)
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:6379/0")


@pytest.fixture(autouse=True)
def cheap_password_hashing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hash with the weakest settings. The real ones are slow on purpose, and the tests
    log in hundreds of times. test_security.py switches this off and checks the real ones.
    """
    hasher = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    monkeypatch.setattr(security, "_hasher", hasher)
    monkeypatch.setattr(security, "_DUMMY_HASH", hasher.hash("nobody"))


async def recreate_database(database_url: str) -> None:
    """Drop and create the test database, so every run starts from nothing."""
    url = make_url(database_url)
    if not (url.database or "").endswith("_test"):
        raise RuntimeError("Refusing to erase a database whose name does not end in _test")
    # A database cannot drop itself, so connect to the built-in "postgres" one. These
    # statements are not allowed inside a transaction, hence AUTOCOMMIT.
    engine = create_async_engine(
        url.set(database="postgres"), isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    async with engine.connect() as connection:
        await connection.execute(text(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)'))
        await connection.execute(text(f'CREATE DATABASE "{url.database}"'))


@pytest.fixture(scope="session")
def alembic_config() -> Config:
    config = Config(toml_file="pyproject.toml")
    config.attributes["database_url"] = TEST_DATABASE_URL
    return config


@pytest.fixture(scope="session")
def database(alembic_config: Config) -> Iterator[str]:
    """Build the schema once per run with the real migrations, not with create_all()."""
    asyncio.run(recreate_database(TEST_DATABASE_URL))
    command.upgrade(alembic_config, "head")
    yield TEST_DATABASE_URL


@pytest.fixture
async def committing_sessions(database: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Separate sessions with real commits. The accounts they save are deleted afterwards."""
    engine = create_async_engine(database, poolclass=NullPool)
    yield async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.execute(text("DELETE FROM users"))  # everything else cascades


@pytest.fixture
async def session(
    committing_sessions: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """The test's own view of the database, for preparing data and checking results.

    AUTOCOMMIT saves every statement at once, so the app sees it. The app uses its own
    connections: if it forgets to commit, its changes are lost here just as in production.
    """
    async with committing_sessions() as session:
        await session.connection(execution_options={"isolation_level": "AUTOCOMMIT"})
        yield session


class FakeEmailSender:
    """Keeps emails in a list. It fits the EmailSender protocol without inheriting from it."""

    def __init__(self) -> None:
        self.sent: list[Email] = []

    async def send(self, email: Email) -> None:
        self.sent.append(email)

    def last_token(self) -> str:
        match = re.search(r"token=(\S+)", self.sent[-1].body)
        assert match is not None, "the last email contains no token"
        return match.group(1)


@pytest.fixture
def emails() -> FakeEmailSender:
    return FakeEmailSender()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,  # the results must not depend on the developer's own .env
        environment="test",
        database_url=PostgresDsn(TEST_DATABASE_URL),
        redis_url=RedisDsn(TEST_REDIS_URL),
        jwt_secret_key=SecretStr("test-only-secret-that-is-long-enough"),
    )


@pytest.fixture
async def app(
    settings: Settings,
    committing_sessions: async_sessionmaker[AsyncSession],  # cleans up afterwards
    emails: FakeEmailSender,
) -> AsyncIterator[FastAPI]:
    """The real app with its own database connections. Only the email sender is replaced."""
    app = create_app(settings)
    app.state.email_sender = emails
    # A new prefix gives every test its own counts. The old ones expire by themselves.
    app.state.rate_limiter = RateLimiter(TEST_REDIS_URL, key_prefix=f"test-{uuid.uuid4()}")
    async with app.router.lifespan_context(app):  # runs startup and shutdown, like Uvicorn
        yield app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """Call the app in memory, with no server or network port."""
    # By default the transport re-raises server errors. We want the real 500 response.
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
async def verified_user(client: AsyncClient, emails: FakeEmailSender) -> None:
    await register(client)
    response = await verify(client, emails.last_token())
    assert response.status_code == 204
