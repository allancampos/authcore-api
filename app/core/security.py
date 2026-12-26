"""Password hashing, random tokens and access tokens."""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import anyio.to_thread
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.core.exceptions import NotAuthenticatedError

ACCESS_TOKEN_LIFETIME = timedelta(minutes=15)
JWT_ALGORITHM = "HS256"
JWT_ISSUER = "authcore-api"
JWT_AUDIENCE = "authcore-api"

# --- Passwords ---

_hasher = PasswordHasher()  # Argon2id with the library defaults: 64 MiB, 3 passes, 4 lanes
_hashing_limit = anyio.CapacityLimiter(4)  # at most 4 at once, so at most 256 MiB
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe())


async def hash_password(password: str) -> str:
    # Hashing is slow on purpose. In a worker thread, it does not block other requests.
    return await anyio.to_thread.run_sync(_hasher.hash, password, limiter=_hashing_limit)


async def verify_password(password: str, password_hash: str | None) -> bool:
    """Check a password. Pass None when there is no such user.

    None still does the full work against a dummy hash. Otherwise the faster reply would
    reveal that the account does not exist.
    """
    try:
        await anyio.to_thread.run_sync(
            _hasher.verify, password_hash or _DUMMY_HASH, password, limiter=_hashing_limit
        )
    except VerifyMismatchError:
        return False
    return password_hash is not None


# --- Random tokens: refresh tokens and emailed tokens ---


def generate_token() -> str:
    return secrets.token_urlsafe(32)  # 256 random bits


def hash_token(token: str) -> str:
    """Hash a random token for storage.

    A fast hash is enough here. Unlike a password, 256 random bits cannot be guessed.
    """
    return hashlib.sha256(token.encode()).hexdigest()


# --- Access tokens ---


@dataclass(frozen=True)
class AccessTokenClaims:
    user_id: uuid.UUID
    session_id: uuid.UUID


def create_access_token(claims: AccessTokenClaims, *, secret: str, now: datetime) -> str:
    payload = {
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "sub": str(claims.user_id),
        "sid": str(claims.session_id),
        "type": "access",
        "iat": now,
        "exp": now + ACCESS_TOKEN_LIFETIME,
    }
    return jwt.encode(payload, secret, algorithm=JWT_ALGORITHM)


def read_access_token(token: str, *, secret: str) -> AccessTokenClaims:
    """Check the signature and every claim, or raise NotAuthenticatedError."""
    try:
        payload = jwt.decode(
            token,
            secret,
            # Never take the algorithm from the token itself: an attacker writes that part.
            algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER,
            audience=JWT_AUDIENCE,
            options={"require": ["iss", "aud", "sub", "sid", "exp"]},
        )
        if payload.get("type") != "access":
            raise NotAuthenticatedError
        return AccessTokenClaims(
            user_id=uuid.UUID(payload["sub"]), session_id=uuid.UUID(payload["sid"])
        )
    except (jwt.InvalidTokenError, ValueError) as error:
        raise NotAuthenticatedError from error


def utc_now() -> datetime:
    return datetime.now(UTC)
