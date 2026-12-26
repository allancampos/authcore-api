import asyncio
import sys
import uuid

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.security import utc_now
from app.models import Role, User
from app.promote_admin import main, promote
from app.repositories.user_repository import UserRepository
from tests.conftest import FakeEmailSender
from tests.helpers import EMAIL, bearer, login, read_me, register, verify

BOB = "bob@example.com"

# Every other route must refuse a request without a token.
PUBLIC = {
    ("GET", "/api/v1/health"),
    ("POST", "/api/v1/auth/register"),
    ("POST", "/api/v1/auth/verify-email"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/refresh"),
    ("POST", "/api/v1/auth/logout"),
    ("POST", "/api/v1/auth/forgot-password"),
    ("POST", "/api/v1/auth/reset-password"),
}


@pytest.fixture
async def admin_token(client: AsyncClient, session: AsyncSession, verified_user: None) -> str:
    await session.execute(update(User).where(User.email == EMAIL).values(role=Role.ADMIN))
    access_token: str = (await login(client)).json()["access_token"]
    return access_token


@pytest.fixture
async def bob_token(client: AsyncClient, emails: FakeEmailSender) -> str:
    await register(client, email=BOB, full_name="Bob")
    await verify(client, emails.last_token())
    access_token: str = (await login(client, email=BOB)).json()["access_token"]
    return access_token


async def set_role(client: AsyncClient, token: str, user_id: str, role: str) -> Response:
    return await client.patch(
        f"/api/v1/admin/users/{user_id}/role", json={"role": role}, headers=bearer(token)
    )


async def my_id(client: AsyncClient, token: str) -> str:
    user_id: str = (await read_me(client, token)).json()["id"]
    return user_id


# --- Who may call what ---


def all_routes(app: FastAPI) -> set[tuple[str, str]]:
    return {
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        for method in methods
    }


async def test_every_route_needs_a_token_unless_listed_as_public(
    app: FastAPI, client: AsyncClient
) -> None:
    """A new route that somebody forgets to protect fails here."""
    routes = all_routes(app)
    assert routes >= PUBLIC
    for method, path in routes - PUBLIC:
        response = await client.request(method, path.replace("{user_id}", str(uuid.uuid4())))
        assert response.status_code == 401, f"{method} {path}"


async def test_ordinary_users_are_refused_on_every_admin_route(
    app: FastAPI, client: AsyncClient, bob_token: str
) -> None:
    routes = {route for route in all_routes(app) if "/admin/" in route[1]}
    assert len(routes) == 2
    for method, path in routes:
        path = path.replace("{user_id}", await my_id(client, bob_token))
        response = await client.request(
            method, path, json={"role": "admin"}, headers=bearer(bob_token)
        )
        assert response.status_code == 403, f"{method} {path}"
        assert response.json()["code"] == "permission_denied"

    assert (await read_me(client, bob_token)).json()["role"] == "user"


# --- List users ---


async def test_admin_can_page_through_all_users(
    client: AsyncClient, session: AsyncSession, admin_token: str
) -> None:
    for number in range(4):
        session.add(User(email=f"user{number}@example.com", password_hash="x", full_name="U"))
    await session.flush()
    await session.execute(update(User).values(created_at=utc_now()))  # the same for all

    seen: list[str] = []
    for offset in (0, 2, 4):
        response = await client.get(
            "/api/v1/admin/users",
            params={"limit": 2, "offset": offset},
            headers=bearer(admin_token),
        )
        assert response.status_code == 200
        assert response.json()["total"] == 5
        seen += [user["id"] for user in response.json()["items"]]

    # Nobody is missing or repeated, and equal times are ordered by id.
    assert len(set(seen)) == 5
    assert seen == sorted(seen)


async def test_user_list_never_contains_password_hashes(
    client: AsyncClient, admin_token: str
) -> None:
    response = await client.get("/api/v1/admin/users", headers=bearer(admin_token))

    [user] = response.json()["items"]
    assert set(user) == {"id", "email", "full_name", "role", "created_at", "email_verified_at"}


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1", f"offset={10**30}"])
async def test_page_size_and_position_are_bounded(
    client: AsyncClient, admin_token: str, query: str
) -> None:
    response = await client.get(f"/api/v1/admin/users?{query}", headers=bearer(admin_token))

    assert response.status_code == 422


# --- Change roles ---


async def test_role_changes_apply_to_tokens_that_already_exist(
    client: AsyncClient, admin_token: str, bob_token: str, caplog: pytest.LogCaptureFixture
) -> None:
    bob_id = await my_id(client, bob_token)

    response = await set_role(client, admin_token, bob_id, "admin")
    assert response.status_code == 200
    assert response.json()["role"] == "admin"
    admin_id = await my_id(client, admin_token)
    assert f"User {bob_id} now has the role admin, set by {admin_id}" in caplog.text
    assert (await client.get("/api/v1/admin/users", headers=bearer(bob_token))).status_code == 200

    await set_role(client, admin_token, bob_id, "user")
    assert (await client.get("/api/v1/admin/users", headers=bearer(bob_token))).status_code == 403


async def test_admin_cannot_change_their_own_role(client: AsyncClient, admin_token: str) -> None:
    response = await set_role(client, admin_token, await my_id(client, admin_token), "user")

    assert response.status_code == 409
    assert response.json()["code"] == "own_role_change"
    assert (await read_me(client, admin_token)).json()["role"] == "admin"


async def test_unverified_user_cannot_become_an_admin(
    client: AsyncClient, session: AsyncSession, admin_token: str
) -> None:
    await register(client, email=BOB)
    bob = await UserRepository(session).get_by_email(BOB)
    assert bob is not None

    response = await set_role(client, admin_token, str(bob.id), "admin")

    assert response.status_code == 409
    assert response.json()["code"] == "email_not_verified"
    assert bob.role is Role.USER


async def test_changing_the_role_of_nobody(client: AsyncClient, admin_token: str) -> None:
    assert (await set_role(client, admin_token, str(uuid.uuid4()), "admin")).status_code == 404
    assert (await set_role(client, admin_token, str(uuid.uuid4()), "owner")).status_code == 422


# --- The server command ---


async def save_user(sessions: async_sessionmaker[AsyncSession], *, verified: bool) -> None:
    async with sessions() as session:
        user = User(email=EMAIL, password_hash="x", full_name="Ana")
        user.email_verified_at = utc_now() if verified else None
        await UserRepository(session).add(user)
        await session.commit()


async def test_command_promotes_a_user(
    committing_sessions: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    await save_user(committing_sessions, verified=True)

    await promote(settings, "ANA@example.com")

    async with committing_sessions() as session:
        user = await UserRepository(session).get_by_email(EMAIL)
        assert user is not None
        assert user.role is Role.ADMIN


@pytest.fixture
def command_line(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["promote_admin", EMAIL])
    monkeypatch.setattr("app.promote_admin.get_settings", lambda: settings)


@pytest.mark.usefixtures("command_line")
async def test_command_reports_the_result(
    committing_sessions: async_sessionmaker[AsyncSession], capsys: pytest.CaptureFixture[str]
) -> None:
    # main() starts its own event loop, so it needs a thread without a running one.
    with pytest.raises(SystemExit, match="No user has the address"):
        await asyncio.to_thread(main)

    await save_user(committing_sessions, verified=False)
    with pytest.raises(SystemExit, match="not been verified"):
        await asyncio.to_thread(main)

    async with committing_sessions() as session:
        await session.execute(update(User).values(email_verified_at=utc_now()))
        await session.commit()
    await asyncio.to_thread(main)
    assert capsys.readouterr().out == f"{EMAIL} is now an admin.\n"
