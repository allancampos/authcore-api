from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_token, utc_now
from app.models import AuthSession, OneTimeToken, RevocationReason
from tests.conftest import FakeEmailSender
from tests.helpers import (
    PASSWORD,
    forgot_password,
    login,
    read_me,
    refresh,
    register,
    reset_password,
    verify,
)

NEW_PASSWORD = "a completely new password"


@pytest.mark.usefixtures("verified_user")
async def test_forgotten_password_can_be_replaced(
    client: AsyncClient, emails: FakeEmailSender, session: AsyncSession
) -> None:
    tokens = (await login(client)).json()

    assert (await forgot_password(client)).status_code == 202
    reset_token = emails.last_token()
    assert (await reset_password(client, reset_token, NEW_PASSWORD)).status_code == 204

    assert emails.sent[-1].subject == "Your password was changed"
    assert (await login(client, password=PASSWORD)).status_code == 401
    assert (await login(client, password=NEW_PASSWORD)).status_code == 200
    # Whoever was logged in before, such as a thief, is out.
    assert (await read_me(client, tokens["access_token"])).status_code == 401
    assert (await refresh(client, tokens["refresh_token"])).status_code == 401
    ended = select(AuthSession.revoked_reason).where(AuthSession.revoked_at.is_not(None))
    assert (await session.scalars(ended)).all() == [RevocationReason.PASSWORD_RESET]


@pytest.mark.usefixtures("verified_user")
async def test_unknown_email_gets_the_same_reply_but_no_email(
    client: AsyncClient, emails: FakeEmailSender
) -> None:
    known = await forgot_password(client)
    sent = len(emails.sent)
    unknown = await forgot_password(client, email="nobody@example.com")

    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    assert len(emails.sent) == sent


@pytest.mark.usefixtures("verified_user")
async def test_reset_token_is_stored_hashed_and_works_once(
    client: AsyncClient, emails: FakeEmailSender, session: AsyncSession
) -> None:
    await forgot_password(client)
    token = emails.last_token()
    hashes = (await session.scalars(select(OneTimeToken.token_hash))).all()
    assert hash_token(token) in hashes
    assert token not in hashes

    assert (await reset_password(client, token, NEW_PASSWORD)).status_code == 204
    response = await reset_password(client, token, "yet another new password")

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_token"
    assert (await login(client, password=NEW_PASSWORD)).status_code == 200


@pytest.mark.usefixtures("verified_user")
async def test_only_the_newest_reset_email_works(
    client: AsyncClient, emails: FakeEmailSender
) -> None:
    await forgot_password(client)
    first = emails.last_token()
    await forgot_password(client)

    assert (await reset_password(client, first, NEW_PASSWORD)).status_code == 400
    assert (await reset_password(client, emails.last_token(), NEW_PASSWORD)).status_code == 204


@pytest.mark.usefixtures("verified_user")
async def test_expired_reset_token_is_rejected(
    client: AsyncClient, emails: FakeEmailSender, session: AsyncSession
) -> None:
    await forgot_password(client)
    await session.execute(update(OneTimeToken).values(expires_at=utc_now() - timedelta(seconds=1)))

    assert (await reset_password(client, emails.last_token(), NEW_PASSWORD)).status_code == 400
    assert (await login(client)).status_code == 200


async def test_verification_token_cannot_reset_a_password(
    client: AsyncClient, emails: FakeEmailSender
) -> None:
    await register(client)

    assert (await reset_password(client, emails.last_token(), NEW_PASSWORD)).status_code == 400


async def test_reset_also_verifies_the_email_and_cancels_older_tokens(
    client: AsyncClient, emails: FakeEmailSender
) -> None:
    await register(client)
    verification_token = emails.last_token()
    await forgot_password(client)
    await reset_password(client, emails.last_token(), NEW_PASSWORD)

    assert (await login(client, password=NEW_PASSWORD)).status_code == 200
    assert (await verify(client, verification_token)).status_code == 400


async def test_asking_for_a_reset_does_not_cancel_the_verification_email(
    client: AsyncClient, emails: FakeEmailSender
) -> None:
    await register(client)
    verification_token = emails.last_token()

    await forgot_password(client)

    assert (await verify(client, verification_token)).status_code == 204


@pytest.mark.usefixtures("verified_user")
async def test_new_password_must_be_long_enough(
    client: AsyncClient, emails: FakeEmailSender
) -> None:
    await forgot_password(client)

    assert (await reset_password(client, emails.last_token(), "too short")).status_code == 422
