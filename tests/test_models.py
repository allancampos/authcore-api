from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError, InvalidRequestError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.models import (
    AuthSession,
    OneTimeToken,
    RefreshToken,
    RevocationReason,
    TokenPurpose,
    User,
)

TOMORROW = datetime.now(UTC) + timedelta(days=1)


@pytest.fixture
async def user(session: AsyncSession) -> User:
    user = User(email="ana@example.com", password_hash="fake-hash", full_name="Ana")
    session.add(user)
    await session.commit()
    return user


@pytest.fixture
async def auth_session(session: AsyncSession, user: User) -> AuthSession:
    auth_session = AuthSession(user_id=user.id, expires_at=TOMORROW)
    session.add(auth_session)
    await session.commit()
    return auth_session


async def test_updated_at_can_be_read_after_a_change(session: AsyncSession, user: User) -> None:
    """Without eager_defaults this line raises MissingGreenlet."""
    user.full_name = "Ana Maria"
    await session.commit()

    assert user.updated_at.tzinfo is not None


async def test_database_rejects_an_unknown_role(session: AsyncSession, user: User) -> None:
    with pytest.raises(IntegrityError, match="ck_users_role"):
        await session.execute(text("UPDATE users SET role = 'superuser'"))


async def test_revoking_requires_a_reason(session: AsyncSession, auth_session: AuthSession) -> None:
    auth_session.revoked_at = datetime.now(UTC)

    with pytest.raises(IntegrityError, match="revocation_is_complete"):
        await session.commit()


async def test_revoking_with_a_reason_is_stored(
    session: AsyncSession, auth_session: AuthSession
) -> None:
    auth_session.revoked_at = datetime.now(UTC)
    auth_session.revoked_reason = RevocationReason.LOGOUT
    await session.commit()

    stored = await session.scalar(text("SELECT revoked_reason FROM auth_sessions"))
    assert stored == "logout"


async def test_deleting_a_user_deletes_everything_they_own(
    session: AsyncSession, user: User, auth_session: AuthSession
) -> None:
    session.add_all(
        [
            RefreshToken(session_id=auth_session.id, token_hash="a" * 64, expires_at=TOMORROW),
            OneTimeToken(
                user_id=user.id,
                purpose=TokenPurpose.VERIFY_EMAIL,
                token_hash="b" * 64,
                expires_at=TOMORROW,
            ),
        ]
    )
    await session.commit()

    await session.delete(user)
    await session.commit()

    for model in (AuthSession, RefreshToken, OneTimeToken):
        assert await session.scalar(select(func.count()).select_from(model)) == 0


async def test_relationships_must_be_loaded_on_purpose(
    session: AsyncSession, user: User, auth_session: AuthSession
) -> None:
    session.expunge_all()  # forget the objects, so the queries below really load them

    plain = await session.scalar(select(AuthSession))
    assert plain is not None
    with pytest.raises(InvalidRequestError, match="lazy='raise'"):
        _ = plain.user

    session.expunge_all()
    loaded = await session.scalar(select(AuthSession).options(joinedload(AuthSession.user)))
    assert loaded is not None
    assert loaded.user.email == user.email
