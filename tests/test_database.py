import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.database import build_engine


async def test_database_errors_do_not_contain_the_values(database: str) -> None:
    """The error goes to the log, where a password hash or an address has no place."""
    engine = build_engine(database)
    async with engine.connect() as connection:
        with pytest.raises(DBAPIError) as error:
            await connection.execute(text("SELECT :value FROM nowhere"), {"value": "hunter2"})
    await engine.dispose()

    assert "nowhere" in str(error.value)
    assert "hunter2" not in str(error.value)
