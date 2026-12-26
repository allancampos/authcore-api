"""How the application connects to PostgreSQL."""

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

CONNECT_TIMEOUT_SECONDS = 5


def build_engine(database_url: str) -> AsyncEngine:
    """Create the engine, which owns the connection pool. One per application."""
    return create_async_engine(
        database_url,
        pool_pre_ping=True,  # replace connections that died, for example after a restart
        hide_parameters=True,  # errors go to the log, and the values include password hashes
        connect_args={"timeout": CONNECT_TIMEOUT_SECONDS},
    )


def build_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create the factory that makes one short-lived session per request."""
    # By default, commit() marks every loaded object as stale and the next attribute access
    # queries again. Async code cannot query from a plain attribute access, so turn that off.
    return async_sessionmaker(engine, expire_on_commit=False)
