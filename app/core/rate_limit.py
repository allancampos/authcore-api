"""Limits on how often one address or one account may call an endpoint."""

import logging
import math
import time
from dataclasses import dataclass

from limits import RateLimitItem, RateLimitItemPerHour, RateLimitItemPerMinute
from limits.aio.strategies import MovingWindowRateLimiter
from limits.errors import StorageError
from limits.storage import storage_from_string
from redis.asyncio import ConnectionPool

from app.core.exceptions import TooManyRequestsError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Limit:
    name: str  # keeps the counts of different limits apart
    rate: RateLimitItem


# Per IP address: stops one machine from trying many accounts.
REGISTER_PER_IP = Limit("register-ip", RateLimitItemPerHour(20))
LOGIN_PER_IP = Limit("login-ip", RateLimitItemPerMinute(20))
FORGOT_PASSWORD_PER_IP = Limit("forgot-password-ip", RateLimitItemPerHour(20))
TOKEN_PER_IP = Limit("token-ip", RateLimitItemPerMinute(60))

# Per account: stops many machines from trying one account, or from filling one inbox.
REGISTER_PER_ACCOUNT = Limit("register-account", RateLimitItemPerHour(5))
LOGIN_PER_ACCOUNT = Limit("login-account", RateLimitItemPerMinute(10, 15))  # per 15 minutes
FORGOT_PASSWORD_PER_ACCOUNT = Limit("forgot-password-account", RateLimitItemPerHour(3))
PASSWORD_CHECK_PER_ACCOUNT = Limit("password-check", RateLimitItemPerMinute(10, 15))


class RateLimiter:
    """Counts requests in Redis, so every copy of the API shares the same counts."""

    def __init__(self, redis_url: str, *, key_prefix: str = "authcore") -> None:
        # Short timeouts: a Redis that hangs must not make every login hang with it.
        self._pool = ConnectionPool.from_url(
            redis_url, socket_connect_timeout=0.5, socket_timeout=0.5
        )
        storage = storage_from_string(
            f"async+{redis_url}",
            implementation="redispy",
            connection_pool=self._pool,  # type: ignore[arg-type]  # passed on to redis-py
            key_prefix=key_prefix,
            wrap_exceptions=True,  # turns any Redis error into StorageError
        )
        self._window = MovingWindowRateLimiter(storage)

    async def check(self, limit: Limit, who: str) -> None:
        """Count one request from `who`, or raise TooManyRequestsError."""
        try:
            if await self._window.hit(limit.rate, limit.name, who):
                return
            stats = await self._window.get_window_stats(limit.rate, limit.name, who)
        except StorageError as error:
            # Redis is down. We choose to stay open: a broken counter should not lock out
            # every user. Passwords are still protected by Argon2 and their length.
            logger.error("Rate limit %r was not checked: %s", limit.name, error)
            return
        raise TooManyRequestsError(retry_after=max(1, math.ceil(stats.reset_time - time.time())))

    async def close(self) -> None:
        await self._pool.aclose()
