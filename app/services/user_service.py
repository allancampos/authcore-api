"""The rules for managing accounts after they exist."""

import logging
import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.email import Email
from app.core.exceptions import (
    EmailNotVerifiedError,
    OwnRoleChangeError,
    UserNotFoundError,
    WrongPasswordError,
)
from app.core.security import hash_password, utc_now, verify_password
from app.models import RevocationReason, Role, TokenPurpose, User
from app.repositories.token_repository import TokenRepository
from app.repositories.user_repository import UserRepository
from app.services.emails import account_deleted_email, password_changed_email

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UserPage:
    items: list[User]
    total: int


class UserService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._users = UserRepository(session)
        self._tokens = TokenRepository(session)

    async def update_profile(self, user: User, *, full_name: str) -> User:
        user.full_name = full_name
        await self._session.commit()
        return user

    async def change_password(
        self, user: User, *, current_password: str, new_password: str
    ) -> Email:
        """Set a new password, end every session and return the email to send."""
        # Hash before locking, so the slow part does not keep others waiting for the row.
        await self._require_password(user, current_password)
        checked_hash = user.password_hash
        new_hash = await hash_password(new_password)
        user = await self._lock_unchanged(user.id, checked_hash)

        user.password_hash = new_hash
        await self._tokens.revoke_all_sessions(user.id, RevocationReason.PASSWORD_CHANGE, utc_now())
        # A reset link that is still in the inbox could undo this change.
        await self._tokens.delete_unused_one_time_tokens(user.id, TokenPurpose.RESET_PASSWORD)
        await self._session.commit()
        return password_changed_email(user.email)

    async def delete_account(self, user: User, *, current_password: str) -> Email:
        """Delete the user for good, with all sessions and tokens."""
        await self._require_password(user, current_password)
        user = await self._lock_unchanged(user.id, user.password_hash)

        email = account_deleted_email(user.email)
        await self._users.delete(user)
        await self._session.commit()
        return email

    async def list_users(self, *, limit: int, offset: int) -> UserPage:
        return UserPage(
            items=await self._users.list_page(limit=limit, offset=offset),
            total=await self._users.count(),
        )

    async def change_role(self, *, admin: User, user_id: uuid.UUID, role: Role) -> User:
        # An admin who demotes themselves by mistake could not undo it.
        if user_id == admin.id:
            raise OwnRoleChangeError
        user = await self._users.get_for_update(user_id)
        return await self._set_role(user, role, changed_by=str(admin.id))

    async def promote_to_admin(self, email: str) -> User:
        """Used by the server command, which is how the first admin comes to exist."""
        user = await self._users.get_by_email_for_update(email)
        return await self._set_role(user, Role.ADMIN, changed_by="the server command")

    async def _set_role(self, user: User | None, role: Role, *, changed_by: str) -> User:
        if user is None:
            raise UserNotFoundError
        # Nobody has proved they own an unverified address. Anyone can still register it
        # again with their own password, so it must not carry admin rights.
        if role is Role.ADMIN and user.email_verified_at is None:
            raise EmailNotVerifiedError
        user.role = role
        await self._session.commit()
        logger.warning("User %s now has the role %s, set by %s", user.id, role.value, changed_by)
        return user

    async def _require_password(self, user: User, password: str) -> None:
        if not await verify_password(password, user.password_hash):
            raise WrongPasswordError

    async def _lock_unchanged(self, user_id: uuid.UUID, checked_hash: str) -> User:
        """Lock the user, and refuse if the password we checked is no longer the current one."""
        user = await self._users.get_for_update(user_id)
        if user is None or user.password_hash != checked_hash:
            raise WrongPasswordError
        return user
