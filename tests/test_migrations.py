import asyncio

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, NullPool, inspect
from sqlalchemy.ext.asyncio import create_async_engine

from app.models import Base

pytestmark = pytest.mark.usefixtures("database")


def read_table_names(database_url: str) -> set[str]:
    async def read() -> set[str]:
        def table_names(connection: Connection) -> set[str]:
            return set(inspect(connection).get_table_names())

        engine = create_async_engine(database_url, poolclass=NullPool)
        async with engine.connect() as connection:
            return await connection.run_sync(table_names)

    return asyncio.run(read())


def test_migrations_match_the_models(alembic_config: Config) -> None:
    """Fails when someone edits a model and forgets the migration."""
    command.check(alembic_config)


def test_migrations_can_be_undone_and_reapplied(alembic_config: Config, database: str) -> None:
    command.downgrade(alembic_config, "base")
    try:
        assert read_table_names(database) == {"alembic_version"}
    finally:
        command.upgrade(alembic_config, "head")  # later tests need the tables

    assert read_table_names(database) == {"alembic_version", *Base.metadata.tables}
