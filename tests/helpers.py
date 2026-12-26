"""Short names for what the tests do over and over."""

import asyncio
from typing import Any

from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

EMAIL = "ana@example.com"
PASSWORD = "correct horse battery staple"


async def register(client: AsyncClient, **changes: Any) -> Response:
    body = {"email": EMAIL, "password": PASSWORD, "full_name": "Ana"} | changes
    return await client.post("/api/v1/auth/register", json=body)


async def verify(client: AsyncClient, token: str) -> Response:
    return await client.post("/api/v1/auth/verify-email", json={"token": token})


async def login(client: AsyncClient, email: str = EMAIL, password: str = PASSWORD) -> Response:
    return await client.post("/api/v1/auth/login", json={"email": email, "password": password})


def bearer(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}


async def read_me(client: AsyncClient, access_token: str) -> Response:
    return await client.get("/api/v1/users/me", headers=bearer(access_token))


async def refresh(client: AsyncClient, refresh_token: str) -> Response:
    return await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})


async def logout(client: AsyncClient, refresh_token: str) -> Response:
    return await client.post("/api/v1/auth/logout", json={"refresh_token": refresh_token})


async def forgot_password(client: AsyncClient, email: str = EMAIL) -> Response:
    return await client.post("/api/v1/auth/forgot-password", json={"email": email})


async def reset_password(client: AsyncClient, token: str, new_password: str) -> Response:
    body = {"token": token, "new_password": new_password}
    return await client.post("/api/v1/auth/reset-password", json=body)


async def wait_until_blocked(sessions: async_sessionmaker[AsyncSession]) -> None:
    """Ask PostgreSQL whether a query is waiting for a lock, instead of guessing with sleep."""
    query = text(
        "SELECT count(*) FROM pg_stat_activity"
        " WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )
    async with asyncio.timeout(5), sessions() as session:
        while not await session.scalar(query):
            await session.rollback()
            await asyncio.sleep(0.02)
