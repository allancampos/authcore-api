"""Make a registered user an admin: uv run python -m app.promote_admin ana@example.com

The API has no way to create the first admin, so nobody can use it to become one. Whoever
runs this command already controls the server.
"""

import argparse
import asyncio
import sys

from app.core.config import Settings, get_settings
from app.core.database import build_engine, build_session_factory
from app.core.exceptions import EmailNotVerifiedError, UserNotFoundError
from app.services.user_service import UserService


async def promote(settings: Settings, email: str) -> None:
    engine = build_engine(str(settings.database_url))
    try:
        async with build_session_factory(engine)() as session:
            await UserService(session).promote_to_admin(email)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Make a registered user an admin.")
    parser.add_argument("email")
    email = parser.parse_args().email
    try:
        asyncio.run(promote(get_settings(), email))
    except UserNotFoundError:
        sys.exit(f"No user has the address {email}.")
    except EmailNotVerifiedError:
        sys.exit(f"{email} has not been verified yet.")
    print(f"{email} is now an admin.")


if __name__ == "__main__":
    main()
