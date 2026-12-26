"""Delete sessions and tokens that can never be used again: python -m app.cleanup

Run it once a day, for example with cron. Expired rows are refused anyway, so a missed run
costs disk space, not security.
"""

import asyncio

from app.core.config import Settings, get_settings
from app.core.database import build_engine, build_session_factory
from app.core.security import utc_now
from app.repositories.token_repository import TokenRepository


async def clean_up(settings: Settings) -> tuple[int, int]:
    """Return how many sessions and how many one-time tokens were deleted."""
    engine = build_engine(str(settings.database_url))
    now = utc_now()
    try:
        async with build_session_factory(engine).begin() as session:  # commits at the end
            tokens = TokenRepository(session)
            return (
                await tokens.delete_expired_sessions(now),
                await tokens.delete_expired_one_time_tokens(now),
            )
    finally:
        await engine.dispose()


def main() -> None:
    sessions, one_time_tokens = asyncio.run(clean_up(get_settings()))
    print(f"Deleted {sessions} expired sessions and {one_time_tokens} expired one-time tokens.")


if __name__ == "__main__":
    main()
