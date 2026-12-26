import asyncio
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.exceptions import WrongPasswordError
from app.core.rate_limit import PASSWORD_CHECK_PER_ACCOUNT
from app.core.security import hash_password
from app.models import AuthSession, OneTimeToken, RefreshToken, RevocationReason, Role, User
from app.repositories.user_repository import UserRepository
from app.services.user_service import UserService
from tests.conftest import FakeEmailSender
from tests.helpers import (
    EMAIL,
    PASSWORD,
    bearer,
    forgot_password,
    login,
    logout,
    read_me,
    refresh,
    register,
    reset_password,
    verify,
    wait_until_blocked,
)

NEW_PASSWORD = "a completely new password"


@pytest.fixture
async def token(client: AsyncClient, verified_user: None) -> str:
    access_token: str = (await login(client)).json()["access_token"]
    return access_token


async def change_password(client: AsyncClient, token: str, **changes: Any) -> Response:
    body = {"current_password": PASSWORD, "new_password": NEW_PASSWORD} | changes
    return await client.post("/api/v1/users/me/change-password", json=body, headers=bearer(token))


async def delete_account(client: AsyncClient, token: str, password: str = PASSWORD) -> Response:
    body = {"current_password": password}
    # HTTPX has no json= on delete(), because a body is unusual there.
    return await client.request("DELETE", "/api/v1/users/me", json=body, headers=bearer(token))


# --- Profile ---


async def test_profile_can_be_updated(client: AsyncClient, token: str) -> None:
    response = await client.patch(
        "/api/v1/users/me", json={"full_name": "  Ana Souza "}, headers=bearer(token)
    )

    assert response.status_code == 200
    assert response.json()["full_name"] == "Ana Souza"
    assert (await read_me(client, token)).json()["full_name"] == "Ana Souza"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"full_name": " "},
        {"full_name": "Ana", "role": "admin"},
        {"full_name": "Ana", "email": "other@example.com"},
        {"full_name": "Ana", "id": "00000000-0000-0000-0000-000000000000"},
    ],
)
async def test_profile_update_accepts_only_a_valid_name(
    client: AsyncClient, token: str, body: dict[str, str]
) -> None:
    before = (await read_me(client, token)).json()

    response = await client.patch("/api/v1/users/me", json=body, headers=bearer(token))

    assert response.status_code == 422
    assert (await read_me(client, token)).json() == before


async def test_changes_reach_only_the_account_of_the_token(
    client: AsyncClient, emails: FakeEmailSender, token: str
) -> None:
    await register(client, email="bob@example.com", full_name="Bob")
    await verify(client, emails.last_token())
    bob = (await login(client, email="bob@example.com")).json()["access_token"]

    await client.patch("/api/v1/users/me", json={"full_name": "Changed"}, headers=bearer(token))
    await delete_account(client, token)

    response = await read_me(client, bob)
    assert response.status_code == 200
    assert response.json()["full_name"] == "Bob"


# --- Change password ---


async def test_changing_the_password_logs_out_every_device(
    client: AsyncClient, emails: FakeEmailSender, session: AsyncSession, token: str
) -> None:
    other_device = (await login(client)).json()

    assert (await change_password(client, token)).status_code == 204

    assert emails.sent[-1].subject == "Your password was changed"
    assert (await read_me(client, token)).status_code == 401
    assert (await refresh(client, other_device["refresh_token"])).status_code == 401
    reasons = (await session.scalars(select(AuthSession.revoked_reason))).all()
    assert reasons == [RevocationReason.PASSWORD_CHANGE] * 2
    assert (await login(client, password=PASSWORD)).status_code == 401
    assert (await login(client, password=NEW_PASSWORD)).status_code == 200


async def test_changing_the_password_does_not_log_out_other_people(
    client: AsyncClient, emails: FakeEmailSender, token: str
) -> None:
    await register(client, email="bob@example.com")
    await verify(client, emails.last_token())
    bob = (await login(client, email="bob@example.com")).json()

    await change_password(client, token)

    assert (await read_me(client, bob["access_token"])).status_code == 200
    assert (await refresh(client, bob["refresh_token"])).status_code == 200


async def test_changing_the_password_keeps_the_reason_of_earlier_logouts(
    client: AsyncClient, session: AsyncSession, token: str
) -> None:
    other_device = (await login(client)).json()
    await logout(client, other_device["refresh_token"])

    await change_password(client, token)

    reasons = (await session.scalars(select(AuthSession.revoked_reason))).all()
    assert set(reasons) == {RevocationReason.LOGOUT, RevocationReason.PASSWORD_CHANGE}


async def test_wrong_current_password_changes_nothing(client: AsyncClient, token: str) -> None:
    response = await change_password(client, token, current_password="wrong")

    assert response.status_code == 400
    assert response.json()["code"] == "wrong_password"
    assert (await read_me(client, token)).status_code == 200
    assert (await login(client)).status_code == 200


async def test_changing_the_password_cancels_reset_links(
    client: AsyncClient, emails: FakeEmailSender, token: str
) -> None:
    await forgot_password(client)
    reset_token = emails.last_token()

    await change_password(client, token)

    assert (await reset_password(client, reset_token, "a third password here")).status_code == 400


async def test_new_password_must_be_long_enough(client: AsyncClient, token: str) -> None:
    assert (await change_password(client, token, new_password="too short")).status_code == 422


async def test_a_stolen_token_cannot_be_used_to_guess_the_password(
    client: AsyncClient, token: str
) -> None:
    """Both routes share one count, so switching between them gives no extra guesses."""
    for _ in range(PASSWORD_CHECK_PER_ACCOUNT.rate.amount):
        assert (await change_password(client, token, current_password="wrong")).status_code == 400

    assert (await change_password(client, token)).status_code == 429
    assert (await delete_account(client, token)).status_code == 429


# --- Delete account ---


async def test_deleting_the_account_removes_everything(
    client: AsyncClient, emails: FakeEmailSender, session: AsyncSession, token: str
) -> None:
    assert (await delete_account(client, token)).status_code == 204

    assert emails.sent[-1].to == EMAIL
    assert emails.sent[-1].subject == "Your account was deleted"
    for model in (User, AuthSession, RefreshToken, OneTimeToken):
        assert await session.scalar(select(func.count()).select_from(model)) == 0
    assert (await read_me(client, token)).status_code == 401
    assert (await login(client)).status_code == 401
    # The address is free again.
    await register(client)
    assert emails.sent[-1].subject == "Confirm your email address"


async def test_deleting_the_account_needs_the_password(client: AsyncClient, token: str) -> None:
    assert (await delete_account(client, token, password="wrong")).status_code == 400
    assert (await read_me(client, token)).status_code == 200


# --- Simultaneous requests, with real commits ---


@pytest.mark.parametrize("action", ["change_password", "delete_account"])
async def test_old_password_stops_working_while_it_is_being_replaced(
    committing_sessions: async_sessionmaker[AsyncSession], action: str
) -> None:
    async with committing_sessions() as session:
        old_hash = await hash_password(PASSWORD)
        await UserRepository(session).add(
            User(email=EMAIL, password_hash=old_hash, full_name="Ana", role=Role.USER)
        )
        await session.commit()

    async with committing_sessions() as first, committing_sessions() as second:
        user = await UserRepository(first).get_by_email_for_update(EMAIL)
        same_user = await UserRepository(second).get_by_email(EMAIL)
        assert user is not None
        assert same_user is not None
        user.password_hash = new_hash = await hash_password(NEW_PASSWORD)
        await first.flush()

        service = UserService(second)
        # Both check the old password successfully, then have to wait for the row.
        slower = asyncio.create_task(
            service.change_password(
                same_user, current_password=PASSWORD, new_password="the attacker's password"
            )
            if action == "change_password"
            else service.delete_account(same_user, current_password=PASSWORD)
        )
        await wait_until_blocked(committing_sessions)
        await first.commit()
        with pytest.raises(WrongPasswordError):
            await slower

    async with committing_sessions() as session:
        saved = await UserRepository(session).get_by_email(EMAIL)
        assert saved is not None
        assert saved.password_hash == new_hash
