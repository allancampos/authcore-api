import asyncio
import os
import re
import uuid
from collections.abc import AsyncIterator, Iterator

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import PostgresDsn, RedisDsn, SecretStr
from sqlalchemy import NullPool, make_url, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.dependencies import get_session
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
async def session(database: str) -> AsyncIterator[AsyncSession]:
    """A session whose changes disappear after the test, even the committed ones.

    The test runs inside one outer transaction. The session's commit() only releases a
    savepoint within it, and the final rollback removes everything.
    """
    engine = create_async_engine(database, poolclass=NullPool)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        async with AsyncSession(
            connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        ) as session:
            yield session
        await transaction.rollback()


@pytest.fixture
async def committing_sessions(database: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Separate sessions with real commits, for tests about simultaneous requests."""
    engine = create_async_engine(database, poolclass=NullPool)
    yield async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.execute(text("DELETE FROM users"))  # everything else cascades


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
    settings: Settings, session: AsyncSession, emails: FakeEmailSender
) -> AsyncIterator[FastAPI]:
    """The real app, with only the database session and the email sender replaced."""
    app = create_app(settings)
    app.dependency_overrides[get_session] = lambda: session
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
