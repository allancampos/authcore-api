import asyncio
import uuid
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from limits import RateLimitItemPerMinute, RateLimitItemPerSecond

from app.api.dependencies import client_address
from app.core.exceptions import TooManyRequestsError
from app.core.rate_limit import LOGIN_PER_ACCOUNT, LOGIN_PER_IP, Limit, RateLimiter
from tests.conftest import TEST_REDIS_URL
from tests.helpers import forgot_password, login, refresh, register

TWO_PER_MINUTE = Limit("test", RateLimitItemPerMinute(2))


@pytest.fixture
async def limiter() -> AsyncIterator[RateLimiter]:
    limiter = RateLimiter(TEST_REDIS_URL, key_prefix=f"test-{uuid.uuid4()}")
    yield limiter
    await limiter.close()


async def test_requests_over_the_limit_are_refused(limiter: RateLimiter) -> None:
    await limiter.check(TWO_PER_MINUTE, "ana")
    await limiter.check(TWO_PER_MINUTE, "ana")
    with pytest.raises(TooManyRequestsError) as error:
        await limiter.check(TWO_PER_MINUTE, "ana")

    assert 55 <= error.value.retry_after <= 60
    await limiter.check(TWO_PER_MINUTE, "bob")  # others are not affected


async def test_requests_are_allowed_again_after_the_window(limiter: RateLimiter) -> None:
    one_per_second = Limit("test", RateLimitItemPerSecond(1))
    await limiter.check(one_per_second, "ana")
    with pytest.raises(TooManyRequestsError) as error:
        await limiter.check(one_per_second, "ana")

    await asyncio.sleep(error.value.retry_after + 0.1)
    await limiter.check(one_per_second, "ana")


async def test_two_copies_of_the_api_share_the_counts() -> None:
    prefix = f"test-{uuid.uuid4()}"
    first = RateLimiter(TEST_REDIS_URL, key_prefix=prefix)
    second = RateLimiter(TEST_REDIS_URL, key_prefix=prefix)
    try:
        await first.check(TWO_PER_MINUTE, "ana")
        await first.check(TWO_PER_MINUTE, "ana")
        with pytest.raises(TooManyRequestsError):
            await second.check(TWO_PER_MINUTE, "ana")
    finally:
        await first.close()
        await second.close()


async def test_every_auth_route_is_limited_by_address(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new route that somebody forgets to limit fails here."""

    async def refuse(self: RateLimiter, limit: Limit, who: str) -> None:
        raise TooManyRequestsError(retry_after=1)

    monkeypatch.setattr(RateLimiter, "check", refuse)
    paths = [path for path in app.openapi()["paths"] if "/auth/" in path]
    assert len(paths) == 7
    for path in paths:
        # No body: the address is checked before anything else.
        assert (await client.post(path)).status_code == 429, path


async def test_repeated_registrations_of_one_address_are_limited(client: AsyncClient) -> None:
    statuses = [(await register(client)).status_code for _ in range(6)]

    assert statuses == [202] * 5 + [429]


async def test_guessing_one_account_is_limited_whatever_the_address(app: FastAPI) -> None:
    for attempt in range(LOGIN_PER_ACCOUNT.rate.amount + 1):
        transport = ASGITransport(app=app, client=(f"192.0.2.{attempt}", 1234))
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await login(client, password="a wrong password")

    assert response.status_code == 429
    assert response.json()["code"] == "too_many_requests"
    assert 1 <= int(response.headers["retry-after"]) <= 15 * 60


async def test_trying_many_accounts_from_one_address_is_limited(client: AsyncClient) -> None:
    statuses = [
        (await login(client, email=f"user{number}@example.com")).status_code
        for number in range(LOGIN_PER_IP.rate.amount + 1)
    ]

    assert statuses == [401] * LOGIN_PER_IP.rate.amount + [429]


@pytest.mark.usefixtures("verified_user")
async def test_reset_emails_to_one_inbox_are_limited(client: AsyncClient) -> None:
    statuses = [(await forgot_password(client)).status_code for _ in range(4)]

    assert statuses == [202, 202, 202, 429]


@pytest.mark.usefixtures("verified_user")
async def test_login_still_works_when_redis_is_down(
    app: FastAPI, client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    await app.state.rate_limiter.close()
    app.state.rate_limiter = RateLimiter("redis://127.0.0.1:1/0")  # nothing listens there

    response = await login(client)

    assert response.status_code == 200
    assert (await refresh(client, response.json()["refresh_token"])).status_code == 200
    assert "'login-ip' was not checked" in caplog.text


async def test_a_redis_that_never_answers_does_not_block_requests() -> None:
    async def say_nothing(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read()  # until the client gives up
        writer.close()

    server = await asyncio.start_server(say_nothing, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    limiter = RateLimiter(f"redis://127.0.0.1:{port}/0")
    async with server, asyncio.timeout(3):
        await limiter.check(TWO_PER_MINUTE, "ana")
        await limiter.close()


@pytest.mark.parametrize(
    ("client", "expected"),
    [
        (("192.0.2.7", 1), "192.0.2.7"),
        (("2001:db8:1:2:aaaa::1", 1), "2001:db8:1:2::/64"),
        (("::ffff:192.0.2.7", 1), "192.0.2.7"),
        (("a-unix-socket", 1), "a-unix-socket"),
        (None, "unknown"),
    ],
)
def test_client_address(client: tuple[str, int] | None, expected: str) -> None:
    headers = [(b"x-forwarded-for", b"203.0.113.99")]  # anyone can send this, so it is ignored
    assert client_address(Request({"type": "http", "client": client, "headers": headers})) == (
        expected
    )
