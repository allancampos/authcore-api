import uuid
from datetime import timedelta
from typing import Any

import jwt
import pytest

from app.core.exceptions import NotAuthenticatedError
from app.core.security import (
    AccessTokenClaims,
    create_access_token,
    generate_token,
    hash_password,
    hash_token,
    read_access_token,
    utc_now,
    verify_password,
)

SECRET = "a-secret-used-only-in-these-tests"


@pytest.fixture(autouse=True)
def cheap_password_hashing() -> None:
    """Replaces the fixture of the same name in conftest.py: here we want the real settings."""


CLAIMS = AccessTokenClaims(user_id=uuid.uuid4(), session_id=uuid.uuid4())


async def test_password_hash_verifies_only_the_right_password() -> None:
    password_hash = await hash_password("correct horse battery")

    # 64 MiB of memory, 3 passes, 4 lanes. Weaker settings would make guessing cheaper.
    assert password_hash.startswith("$argon2id$v=19$m=65536,t=3,p=4$")
    assert await verify_password("correct horse battery", password_hash)
    assert not await verify_password("wrong horse battery", password_hash)


async def test_same_password_hashes_differently_each_time() -> None:
    """Each hash has its own random salt, so equal passwords cannot be spotted."""
    assert await hash_password("same password") != await hash_password("same password")


async def test_verifying_without_a_user_is_always_false() -> None:
    assert not await verify_password("anything", None)


def test_random_tokens_are_unique_and_stored_as_sha256() -> None:
    assert generate_token() != generate_token()
    assert hash_token("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_access_token_round_trip() -> None:
    token = create_access_token(CLAIMS, secret=SECRET, now=utc_now())

    assert read_access_token(token, secret=SECRET) == CLAIMS


def test_expired_access_token_is_rejected() -> None:
    token = create_access_token(CLAIMS, secret=SECRET, now=utc_now() - timedelta(minutes=16))

    with pytest.raises(NotAuthenticatedError):
        read_access_token(token, secret=SECRET)


def test_token_signed_with_another_secret_is_rejected() -> None:
    token = create_access_token(CLAIMS, secret="b" * 40, now=utc_now())

    with pytest.raises(NotAuthenticatedError):
        read_access_token(token, secret=SECRET)


def test_unsigned_token_is_rejected() -> None:
    """The classic JWT attack: claim that the algorithm is "none"."""
    good = create_access_token(CLAIMS, secret=SECRET, now=utc_now())
    payload = jwt.decode(good, options={"verify_signature": False})
    unsigned = jwt.encode(payload, key=None, algorithm="none")

    with pytest.raises(NotAuthenticatedError):
        read_access_token(unsigned, secret=SECRET)


@pytest.mark.parametrize(
    "change",
    [
        {"iss": "someone-else"},
        {"aud": "another-api"},
        {"type": "refresh"},
        {"sub": "not-a-uuid"},
        {"sid": None},
        {"exp": None},
    ],
)
def test_wrong_or_missing_claims_are_rejected(change: dict[str, Any]) -> None:
    good = create_access_token(CLAIMS, secret=SECRET, now=utc_now())
    payload = jwt.decode(good, options={"verify_signature": False}) | change
    payload = {name: value for name, value in payload.items() if value is not None}
    changed = jwt.encode(payload, SECRET, algorithm="HS256")

    with pytest.raises(NotAuthenticatedError):
        read_access_token(changed, secret=SECRET)
