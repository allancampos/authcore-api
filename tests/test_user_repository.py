import uuid

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Role, User
from app.repositories.user_repository import UserRepository


def make_user(email: str = "ana@example.com") -> User:
    return User(email=email, password_hash="fake-hash", full_name="Ana")


@pytest.fixture
def users(session: AsyncSession) -> UserRepository:
    return UserRepository(session)


async def test_new_user_gets_safe_defaults(users: UserRepository) -> None:
    user = make_user()

    await users.add(user)

    assert user.role is Role.USER
    assert user.email_verified_at is None
    assert user.created_at.tzinfo is not None


async def test_user_can_be_found_by_id_and_by_email(users: UserRepository) -> None:
    user = make_user()
    await users.add(user)

    assert await users.get(user.id) is user
    assert await users.get_by_email("ana@example.com") is user


async def test_missing_user_is_none(users: UserRepository) -> None:
    assert await users.get(uuid.uuid4()) is None
    assert await users.get_by_email("nobody@example.com") is None


async def test_email_lookup_ignores_case_and_spaces(users: UserRepository) -> None:
    user = make_user(email=" Ana@Example.COM ")
    await users.add(user)

    assert user.email == "ana@example.com"
    assert await users.get_by_email("ANA@example.com") is user


async def test_duplicate_email_is_rejected_by_the_database(users: UserRepository) -> None:
    await users.add(make_user("ana@example.com"))

    with pytest.raises(IntegrityError, match="uq_users_email"):
        await users.add(make_user("ANA@example.com"))


async def test_deleted_user_is_gone(users: UserRepository) -> None:
    user = make_user()
    await users.add(user)

    await users.delete(user)

    assert await users.get_by_email("ana@example.com") is None
