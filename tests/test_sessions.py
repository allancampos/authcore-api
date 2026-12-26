import asyncio
from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.exceptions import InvalidCredentialsError, InvalidRefreshTokenError
from app.core.security import hash_password, utc_now
from app.models import AuthSession, OneTimeToken, RefreshToken, RevocationReason, TokenPurpose, User
from app.repositories.user_repository import UserRepository
from app.services.auth_service import AuthService, TokenPair
from tests.helpers import (
    EMAIL,
    PASSWORD,
    forgot_password,
    login,
    logout,
    read_me,
    refresh,
    wait_until_blocked,
)

# --- Lifetimes ---


@pytest.mark.usefixtures("verified_user")
async def test_everything_expires_when_the_design_says(
    client: AsyncClient, session: AsyncSession
) -> None:
    await login(client)
    await forgot_password(client)

    one_time = select(OneTimeToken.created_at, OneTimeToken.expires_at)
    expected = [
        (select(AuthSession.created_at, AuthSession.expires_at), timedelta(days=30)),
        (select(RefreshToken.created_at, RefreshToken.expires_at), timedelta(days=7)),
        (one_time.where(OneTimeToken.purpose == TokenPurpose.VERIFY_EMAIL), timedelta(hours=24)),
        (
            one_time.where(OneTimeToken.purpose == TokenPurpose.RESET_PASSWORD),
            timedelta(minutes=30),
        ),
    ]
    for query, lifetime in expected:
        created_at, expires_at = (await session.execute(query)).one()
        assert abs(expires_at - created_at - lifetime) < timedelta(seconds=10)


# --- Refresh ---


@pytest.mark.usefixtures("verified_user")
async def test_refresh_returns_new_working_tokens(client: AsyncClient) -> None:
    old = (await login(client)).json()

    response = await refresh(client, old["refresh_token"])

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    new = response.json()
    assert new["refresh_token"] != old["refresh_token"]
    assert (await read_me(client, new["access_token"])).status_code == 200
    assert (await refresh(client, new["refresh_token"])).status_code == 200


@pytest.mark.usefixtures("verified_user")
async def test_reusing_a_refresh_token_ends_the_session(
    client: AsyncClient, session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    stolen = (await login(client)).json()["refresh_token"]
    current = (await refresh(client, stolen)).json()

    response = await refresh(client, stolen)

    assert response.status_code == 401
    assert response.json()["code"] == "invalid_refresh_token"
    # The newest tokens die too: we cannot know which side holds them.
    assert (await refresh(client, current["refresh_token"])).status_code == 401
    assert (await read_me(client, current["access_token"])).status_code == 401
    record = (await session.scalars(select(AuthSession))).one()
    assert record.revoked_reason == RevocationReason.TOKEN_REUSE
    assert "reused" in caplog.text
    assert stolen not in caplog.text


@pytest.mark.usefixtures("verified_user")
async def test_logging_out_after_a_theft_does_not_hide_the_reason(
    client: AsyncClient, session: AsyncSession
) -> None:
    stolen = (await login(client)).json()["refresh_token"]
    current = (await refresh(client, stolen)).json()["refresh_token"]
    await refresh(client, stolen)

    await logout(client, current)

    reason = (await session.scalars(select(AuthSession.revoked_reason))).one()
    assert reason == RevocationReason.TOKEN_REUSE


@pytest.mark.usefixtures("verified_user")
async def test_reuse_does_not_end_other_sessions(client: AsyncClient) -> None:
    phone = (await login(client)).json()
    laptop = (await login(client)).json()
    await refresh(client, phone["refresh_token"])
    await refresh(client, phone["refresh_token"])

    assert (await read_me(client, phone["access_token"])).status_code == 401
    assert (await read_me(client, laptop["access_token"])).status_code == 200


@pytest.mark.usefixtures("verified_user")
async def test_expired_refresh_token_is_rejected(
    client: AsyncClient, session: AsyncSession
) -> None:
    tokens = (await login(client)).json()
    await session.execute(update(RefreshToken).values(expires_at=utc_now() - timedelta(seconds=1)))

    assert (await refresh(client, tokens["refresh_token"])).status_code == 401
    # Only the refresh token is too old. Nothing suspicious happened, so the session stays.
    assert (await read_me(client, tokens["access_token"])).status_code == 200


@pytest.mark.usefixtures("verified_user")
async def test_refreshing_does_not_extend_the_session(
    client: AsyncClient, session: AsyncSession
) -> None:
    tokens = (await login(client)).json()
    end = utc_now() + timedelta(days=2)
    await session.execute(update(AuthSession).values(expires_at=end))

    tokens = (await refresh(client, tokens["refresh_token"])).json()

    newest = select(RefreshToken).where(RefreshToken.used_at.is_(None))
    assert (await session.scalars(newest)).one().expires_at == end

    await session.execute(update(AuthSession).values(expires_at=utc_now() - timedelta(seconds=1)))
    assert (await refresh(client, tokens["refresh_token"])).status_code == 401


async def test_unknown_refresh_token_is_rejected(client: AsyncClient) -> None:
    response = await refresh(client, "made-up")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


# --- Logout ---


@pytest.mark.usefixtures("verified_user")
async def test_logout_ends_both_tokens_at_once(client: AsyncClient, session: AsyncSession) -> None:
    tokens = (await login(client)).json()

    assert (await logout(client, tokens["refresh_token"])).status_code == 204

    assert (await read_me(client, tokens["access_token"])).status_code == 401
    assert (await refresh(client, tokens["refresh_token"])).status_code == 401
    record = (await session.scalars(select(AuthSession))).one()
    assert record.revoked_reason == RevocationReason.LOGOUT


@pytest.mark.usefixtures("verified_user")
async def test_logout_leaves_other_sessions_alone(client: AsyncClient) -> None:
    phone = (await login(client)).json()
    laptop = (await login(client)).json()

    await logout(client, phone["refresh_token"])

    assert (await read_me(client, laptop["access_token"])).status_code == 200


@pytest.mark.usefixtures("verified_user")
async def test_logging_out_twice_or_with_an_unknown_token_is_fine(client: AsyncClient) -> None:
    token = (await login(client)).json()["refresh_token"]

    for value in (token, token, "made-up"):
        assert (await logout(client, value)).status_code == 204


# --- Simultaneous requests, with real commits ---


@pytest.fixture
async def saved_user(committing_sessions: async_sessionmaker[AsyncSession]) -> None:
    async with committing_sessions() as session:
        user = User(
            email=EMAIL,
            password_hash=await hash_password(PASSWORD),
            full_name="Ana",
            email_verified_at=utc_now(),
        )
        await UserRepository(session).add(user)
        await session.commit()


@pytest.mark.usefixtures("saved_user")
async def test_revocation_after_reuse_survives_the_error(
    committing_sessions: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    """Raising the error rolls the request back, so the revocation must be saved before it."""
    async with committing_sessions() as session:
        service = AuthService(session, settings)
        tokens = await service.login(email=EMAIL, password=PASSWORD)
        await service.refresh(tokens.refresh_token)
    async with committing_sessions() as session:
        with pytest.raises(InvalidRefreshTokenError):
            await AuthService(session, settings).refresh(tokens.refresh_token)

    async with committing_sessions() as session:
        record = (await session.scalars(select(AuthSession))).one()
        assert record.revoked_reason == RevocationReason.TOKEN_REUSE


@pytest.mark.usefixtures("saved_user")
async def test_simultaneous_refreshes_cannot_both_succeed(
    committing_sessions: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    async with committing_sessions() as session:
        tokens = await AuthService(session, settings).login(email=EMAIL, password=PASSWORD)

    async def refresh_once() -> TokenPair:
        async with committing_sessions() as session:
            return await AuthService(session, settings).refresh(tokens.refresh_token)

    results = await asyncio.gather(*(refresh_once() for _ in range(5)), return_exceptions=True)

    assert sum(isinstance(result, TokenPair) for result in results) == 1
    assert sum(isinstance(result, InvalidRefreshTokenError) for result in results) == 4


@pytest.mark.usefixtures("saved_user")
async def test_refresh_waits_when_the_account_is_being_deleted(
    committing_sessions: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    async with committing_sessions() as session:
        tokens = await AuthService(session, settings).login(email=EMAIL, password=PASSWORD)

    async with committing_sessions() as first, committing_sessions() as second:
        users = UserRepository(first)
        user = await users.get_by_email_for_update(EMAIL)
        assert user is not None
        await users.delete(user)
        slower = asyncio.create_task(AuthService(second, settings).refresh(tokens.refresh_token))
        await wait_until_blocked(committing_sessions)
        await first.commit()
        with pytest.raises(InvalidRefreshTokenError):
            await slower


@pytest.mark.usefixtures("saved_user")
async def test_refresh_locks_the_session_before_the_token(
    committing_sessions: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    """Deleting a user locks in this order too. The opposite order could cause a deadlock."""
    async with committing_sessions() as session:
        tokens = await AuthService(session, settings).login(email=EMAIL, password=PASSWORD)

    async with committing_sessions() as first, committing_sessions() as second:
        await first.execute(select(AuthSession).with_for_update())
        slower = asyncio.create_task(AuthService(second, settings).refresh(tokens.refresh_token))
        await wait_until_blocked(committing_sessions)
        # NOWAIT raises an error if the waiting request already holds the token.
        await first.execute(select(RefreshToken).with_for_update(nowait=True))
        await first.commit()
        assert isinstance(await slower, TokenPair)


@pytest.mark.usefixtures("saved_user")
async def test_old_password_cannot_log_in_while_it_is_being_replaced(
    committing_sessions: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    async with committing_sessions() as first, committing_sessions() as second:
        user = await UserRepository(first).get_by_email_for_update(EMAIL)
        assert user is not None
        user.password_hash = await hash_password("a completely new password")
        await first.flush()
        # This login reads the old hash and finds the password right, then has to wait.
        slower = asyncio.create_task(
            AuthService(second, settings).login(email=EMAIL, password=PASSWORD)
        )
        await wait_until_blocked(committing_sessions)
        await first.commit()
        with pytest.raises(InvalidCredentialsError):
            await slower
