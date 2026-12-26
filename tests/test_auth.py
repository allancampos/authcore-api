import asyncio
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.email import Email
from app.core.security import hash_token, utc_now
from app.models import AuthSession, OneTimeToken, RefreshToken, RevocationReason, User
from app.repositories.user_repository import UserRepository
from app.services.auth_service import AuthService
from tests.conftest import FakeEmailSender
from tests.helpers import EMAIL, PASSWORD, login, read_me, register, verify, wait_until_blocked

# --- The whole journey ---


async def test_new_user_can_register_verify_and_log_in(
    client: AsyncClient, emails: FakeEmailSender
) -> None:
    response = await register(client)
    assert response.status_code == 202
    assert emails.sent[-1].to == EMAIL

    response = await verify(client, emails.last_token())
    assert response.status_code == 204

    response = await login(client)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    tokens = response.json()
    assert tokens["token_type"] == "bearer"
    assert tokens["expires_in"] == 900

    response = await read_me(client, tokens["access_token"])
    assert response.status_code == 200
    me = response.json()
    assert me["email"] == EMAIL
    assert me["role"] == "user"
    assert set(me) == {"id", "email", "full_name", "role", "created_at"}


# --- Registration ---


async def test_password_and_token_are_never_stored_readable(
    client: AsyncClient, emails: FakeEmailSender, session: AsyncSession
) -> None:
    await register(client)

    user = (await session.scalars(select(User))).one()
    record = (await session.scalars(select(OneTimeToken))).one()
    assert PASSWORD not in user.password_hash
    assert record.token_hash == hash_token(emails.last_token())


@pytest.mark.usefixtures("verified_user")
async def test_existing_email_gets_the_same_reply_as_a_new_one(
    client: AsyncClient, emails: FakeEmailSender, session: AsyncSession
) -> None:
    taken = await register(client, email="ANA@example.com", password="a stranger's password")
    new = await register(client, email="new@example.com")

    assert (taken.status_code, taken.json()) == (new.status_code, new.json())
    assert await session.scalar(select(func.count()).select_from(User)) == 2
    # Only the owner of the address learns the truth, and their password still works.
    assert emails.sent[-2].subject == "You already have an account"
    assert (await login(client)).status_code == 200


async def test_account_is_not_locked_while_its_email_is_sent(
    client: AsyncClient,
    app: FastAPI,
    verified_user: None,
    committing_sessions: async_sessionmaker[AsyncSession],
) -> None:
    """Otherwise a slow mail server would keep the owner from logging in."""
    locked_accounts: list[str] = []

    class LockingEmailSender:
        async def send(self, email: Email) -> None:
            async with committing_sessions() as other:
                # NOWAIT raises an error at once if another transaction holds the row.
                query = select(User.email).with_for_update(nowait=True)
                locked_accounts.extend(await other.scalars(query))

    app.state.email_sender = LockingEmailSender()
    await register(client)

    assert locked_accounts == [EMAIL]


async def test_final_slash_in_the_frontend_address_does_no_harm(
    client: AsyncClient, app: FastAPI, settings: Settings, emails: FakeEmailSender
) -> None:
    app.state.settings = settings.model_copy(update={"frontend_url": "https://app.example.com/"})

    await register(client)

    assert "https://app.example.com/verify-email?token=" in emails.sent[-1].body


async def test_registering_again_before_verifying_starts_over(
    client: AsyncClient, emails: FakeEmailSender
) -> None:
    await register(client, password="the first password")
    old_token = emails.last_token()
    await register(client, password="the second password", full_name="Ana Souza")

    assert (await verify(client, old_token)).status_code == 400
    assert (await verify(client, emails.last_token())).status_code == 204
    assert (await login(client, password="the first password")).status_code == 401
    response = await login(client, password="the second password")
    assert (await read_me(client, response.json()["access_token"])).json()["full_name"] == (
        "Ana Souza"
    )


async def test_registering_again_does_not_cancel_the_links_of_others(
    client: AsyncClient, emails: FakeEmailSender
) -> None:
    await register(client, email="bob@example.com")
    token_of_bob = emails.last_token()

    await register(client)
    await register(client)

    assert (await verify(client, token_of_bob)).status_code == 204


@pytest.mark.parametrize(
    "change",
    [
        {"email": "not-an-email"},
        {"password": "too short"},
        {"password": "x" * 129},
        {"full_name": "   "},
        {"full_name": "Ana\x00"},
        {"role": "admin"},
    ],
)
async def test_invalid_registration_is_rejected(
    client: AsyncClient, emails: FakeEmailSender, change: dict[str, str]
) -> None:
    response = await register(client, **change)

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    assert emails.sent == []


async def test_text_that_is_not_valid_unicode_is_rejected(client: AsyncClient) -> None:
    """JSON can escape half of a character pair. Hashing such a password would crash."""
    body = r'{"email": "ana@example.com", "full_name": "Ana", "password": "%s"}' % (r"\ud800" * 20)

    response = await client.post("/api/v1/auth/register", content=body)

    assert response.status_code == 422


# --- Email verification ---


async def test_verification_token_works_once(client: AsyncClient, emails: FakeEmailSender) -> None:
    await register(client)

    assert (await verify(client, emails.last_token())).status_code == 204
    second = await verify(client, emails.last_token())

    assert second.status_code == 400
    assert second.json()["code"] == "invalid_token"


async def test_verifying_uses_up_only_your_own_token(
    client: AsyncClient, emails: FakeEmailSender
) -> None:
    await register(client, email="bob@example.com")
    token_of_bob = emails.last_token()
    await register(client)

    assert (await verify(client, emails.last_token())).status_code == 204
    assert (await verify(client, token_of_bob)).status_code == 204


async def test_expired_verification_token_is_rejected(
    client: AsyncClient, emails: FakeEmailSender, session: AsyncSession
) -> None:
    await register(client)
    await session.execute(update(OneTimeToken).values(expires_at=utc_now() - timedelta(seconds=1)))

    assert (await verify(client, emails.last_token())).status_code == 400
    assert (await login(client)).status_code == 401


async def test_unknown_verification_token_is_rejected(client: AsyncClient) -> None:
    assert (await verify(client, "made-up")).status_code == 400


# --- Login ---


async def test_login_failures_are_indistinguishable(
    client: AsyncClient, emails: FakeEmailSender
) -> None:
    await register(client)
    unverified = await login(client)
    await verify(client, emails.last_token())
    wrong_password = await login(client, password="wrong horse battery staple")
    unknown_email = await login(client, email="nobody@example.com")

    for response in (unverified, wrong_password, unknown_email):
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
        assert response.json() == wrong_password.json()


@pytest.mark.usefixtures("verified_user")
async def test_login_ignores_the_case_of_the_email(client: AsyncClient) -> None:
    assert (await login(client, email="Ana@Example.com")).status_code == 200


@pytest.mark.usefixtures("verified_user")
async def test_login_stores_only_the_hash_of_the_refresh_token(
    client: AsyncClient, session: AsyncSession
) -> None:
    tokens = (await login(client)).json()

    record = (await session.scalars(select(RefreshToken))).one()
    assert record.token_hash == hash_token(tokens["refresh_token"])


# --- The current user ---


async def test_protected_route_needs_a_token(client: AsyncClient) -> None:
    response = await client.get("/api/v1/users/me")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["code"] == "not_authenticated"


@pytest.mark.usefixtures("verified_user")
async def test_refresh_token_is_not_accepted_as_an_access_token(client: AsyncClient) -> None:
    tokens = (await login(client)).json()

    assert (await read_me(client, tokens["refresh_token"])).status_code == 401


@pytest.mark.usefixtures("verified_user")
@pytest.mark.parametrize(
    "ended",
    [
        {"revoked_at": utc_now(), "revoked_reason": RevocationReason.LOGOUT},
        {"expires_at": utc_now() - timedelta(seconds=1)},
    ],
    ids=["revoked", "expired"],
)
async def test_access_token_dies_with_its_session(
    client: AsyncClient, session: AsyncSession, ended: dict[str, Any]
) -> None:
    """The token itself is still correctly signed and has 15 minutes left."""
    tokens = (await login(client)).json()
    assert (await read_me(client, tokens["access_token"])).status_code == 200

    await session.execute(update(AuthSession).values(**ended))

    assert (await read_me(client, tokens["access_token"])).status_code == 401


# --- Simultaneous requests ---


async def test_simultaneous_registrations_create_one_account(
    committing_sessions: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    async with committing_sessions() as first, committing_sessions() as second:
        # The first request has inserted the user but has not committed yet.
        await UserRepository(first).add(User(email=EMAIL, password_hash="x", full_name="Ana"))
        slower = asyncio.create_task(
            AuthService(second, settings).register(email=EMAIL, password=PASSWORD, full_name="Ana")
        )
        await wait_until_blocked(committing_sessions)
        await first.commit()
        email = await slower

    assert email.subject == "You already have an account"
    async with committing_sessions() as session:
        assert await session.scalar(select(func.count()).select_from(User)) == 1


async def test_a_stranger_cannot_change_the_password_during_verification(
    committing_sessions: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    async with committing_sessions() as session:
        await AuthService(session, settings).register(
            email=EMAIL, password=PASSWORD, full_name="Ana"
        )

    async with committing_sessions() as owner, committing_sessions() as stranger:
        # The owner's verification has locked the user but has not committed yet.
        user = await UserRepository(owner).get_by_email_for_update(EMAIL)
        assert user is not None
        attack = asyncio.create_task(
            AuthService(stranger, settings).register(
                email=EMAIL, password="a stranger's password", full_name="Eve"
            )
        )
        await wait_until_blocked(committing_sessions)
        user.email_verified_at = utc_now()
        await owner.commit()
        email = await attack

    assert email.subject == "You already have an account"
    async with committing_sessions() as session:
        await AuthService(session, settings).login(email=EMAIL, password=PASSWORD)
