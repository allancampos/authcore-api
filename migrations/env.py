"""Alembic runs this file for every command that touches the database."""

import asyncio
import logging

from alembic import context
from sqlalchemy import Connection, pool
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings
from app.models import Base


def run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


async def connect_and_run() -> None:
    # Tests pass their own database URL. The command line uses the application settings.
    database_url = context.config.attributes.get("database_url")
    engine = create_async_engine(
        database_url or str(get_settings().database_url), poolclass=pool.NullPool
    )
    async with engine.connect() as connection:
        # Alembic itself is synchronous. run_sync bridges it to the async connection.
        await connection.run_sync(run_migrations)
    await engine.dispose()


if context.is_offline_mode():
    raise SystemExit("Offline mode (--sql) is not supported.")

logging.basicConfig(format="%(message)s")
logging.getLogger("alembic").setLevel(logging.INFO)
asyncio.run(connect_and_run())
