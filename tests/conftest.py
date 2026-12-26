import asyncio
import os
from collections.abc import AsyncIterator, Iterator

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import PostgresDsn, SecretStr
from sqlalchemy import NullPool, make_url, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.api.dependencies import get_session
from app.core.config import Settings
from app.main import create_app

# The default matches the development database in .env.example.
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://authcore:local-development-only@127.0.0.1:5432/authcore_test",
)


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
def settings() -> Settings:
    return Settings(
        environment="test",
        database_url=PostgresDsn(TEST_DATABASE_URL),
        jwt_secret_key=SecretStr("test-only-secret-that-is-long-enough"),
    )


@pytest.fixture
def app(settings: Settings, session: AsyncSession) -> FastAPI:
    """The real app, with its database session replaced by the test's own."""
    app = create_app(settings)
    app.dependency_overrides[get_session] = lambda: session
    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """Call the app in memory, with no server or network port."""
    # By default the transport re-raises server errors. We want the real 500 response.
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
