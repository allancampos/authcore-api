from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cleanup import clean_up, main
from app.core.config import Settings
from app.core.security import utc_now
from app.models import AuthSession, OneTimeToken, RefreshToken, TokenPurpose, User


@pytest.fixture
async def user(session: AsyncSession) -> User:
    user = User(email="ana@example.com", password_hash="hash", full_name="Ana")
    session.add(user)
    await session.flush()
    return user


async def add_session(session: AsyncSession, user: User, *, expires_in: timedelta) -> AuthSession:
    """A login with one used refresh token that expired long ago."""
    auth_session = AuthSession(user_id=user.id, expires_at=utc_now() + expires_in)
    session.add(auth_session)
    await session.flush()
    long_ago = utc_now() - timedelta(days=20)
    session.add(
        RefreshToken(
            session_id=auth_session.id,
            token_hash=str(auth_session.id),
            expires_at=long_ago,
            used_at=long_ago,
        )
    )
    await session.flush()
    return auth_session


async def test_only_expired_sessions_are_deleted(
    settings: Settings, session: AsyncSession, user: User
) -> None:
    await add_session(session, user, expires_in=timedelta(seconds=-1))
    active = await add_session(session, user, expires_in=timedelta(minutes=1))

    assert await clean_up(settings) == (1, 0)

    assert list(await session.scalars(select(AuthSession.id))) == [active.id]
    # The used token of the active session stays, or its theft would go unnoticed.
    assert list(await session.scalars(select(RefreshToken.session_id))) == [active.id]


async def test_only_expired_one_time_tokens_are_deleted(
    settings: Settings, session: AsyncSession, user: User
) -> None:
    for name, expires_in in (("expired", -1), ("valid", 60)):
        session.add(
            OneTimeToken(
                user_id=user.id,
                purpose=TokenPurpose.VERIFY_EMAIL,
                token_hash=name,
                expires_at=utc_now() + timedelta(seconds=expires_in),
            )
        )
    await session.flush()

    assert await clean_up(settings) == (0, 1)

    assert list(await session.scalars(select(OneTimeToken.token_hash))) == ["valid"]
    assert await session.scalar(select(func.count()).select_from(User)) == 1


def test_command_says_what_it_deleted(
    settings: Settings,
    database: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("app.cleanup.get_settings", lambda: settings)

    main()

    assert capsys.readouterr().out == (
        "Deleted 0 expired sessions and 0 expired one-time tokens.\n"
    )
