"""One long test that uses the API the way a real client does."""

from httpx import AsyncClient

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
)

SECOND_PASSWORD = "the second long password"
THIRD_PASSWORD = "the third long password"


async def test_life_of_an_account(client: AsyncClient, emails: FakeEmailSender) -> None:
    # Join
    await register(client)
    assert (await login(client)).status_code == 401  # not verified yet
    await verify(client, emails.last_token())
    phone = (await login(client)).json()
    laptop = (await login(client)).json()

    # Use it for a while
    phone = (await refresh(client, phone["refresh_token"])).json()
    response = await client.patch(
        "/api/v1/users/me", json={"full_name": "Ana Souza"}, headers=bearer(phone["access_token"])
    )
    assert response.status_code == 200
    assert (await read_me(client, laptop["access_token"])).json()["full_name"] == "Ana Souza"

    # Log out of the laptop only
    await logout(client, laptop["refresh_token"])
    assert (await read_me(client, laptop["access_token"])).status_code == 401
    assert (await read_me(client, phone["access_token"])).status_code == 200

    # Change the password, then forget the new one
    response = await client.post(
        "/api/v1/users/me/change-password",
        json={"current_password": PASSWORD, "new_password": SECOND_PASSWORD},
        headers=bearer(phone["access_token"]),
    )
    assert response.status_code == 204
    assert (await refresh(client, phone["refresh_token"])).status_code == 401
    await forgot_password(client)
    await reset_password(client, emails.last_token(), THIRD_PASSWORD)
    assert (await login(client, password=SECOND_PASSWORD)).status_code == 401
    phone = (await login(client, password=THIRD_PASSWORD)).json()

    # Leave
    response = await client.request(
        "DELETE",
        "/api/v1/users/me",
        json={"current_password": THIRD_PASSWORD},
        headers=bearer(phone["access_token"]),
    )
    assert response.status_code == 204
    assert (await refresh(client, phone["refresh_token"])).status_code == 401
    assert (await login(client, password=THIRD_PASSWORD)).status_code == 401

    assert {email.to for email in emails.sent} == {EMAIL}
    assert [email.subject for email in emails.sent] == [
        "Confirm your email address",
        "Your password was changed",
        "Reset your password",
        "Your password was changed",
        "Your account was deleted",
    ]
