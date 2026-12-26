import uuid
from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.models import (
    AuthSession,
    OneTimeToken,
    RefreshToken,
    RevocationReason,
    TokenPurpose,
)


class TokenRepository:
    """Every query about sessions and tokens. Like UserRepository, it never commits."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, record: AuthSession | RefreshToken | OneTimeToken) -> None:
        self._session.add(record)
        await self._session.flush()

    async def get_active_session(self, session_id: uuid.UUID, now: datetime) -> AuthSession | None:
        """Find a session that is neither revoked nor expired, together with its user."""
        query = (
            select(AuthSession)
            .options(joinedload(AuthSession.user))
            .where(
                AuthSession.id == session_id,
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > now,
            )
        )
        return await self._session.scalar(query)

    async def get_session_for_update(self, session_id: uuid.UUID) -> AuthSession | None:
        """Load the session and lock the row: others wait until this transaction ends."""
        return await self._session.get(
            AuthSession, session_id, with_for_update=True, populate_existing=True
        )

    async def revoke_session(
        self, session_id: uuid.UUID, reason: RevocationReason, now: datetime
    ) -> None:
        """End one session. If it already ended, the first time and reason are kept."""
        await self._session.execute(
            update(AuthSession)
            .where(AuthSession.id == session_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=now, revoked_reason=reason)
        )

    async def revoke_all_sessions(
        self, user_id: uuid.UUID, reason: RevocationReason, now: datetime
    ) -> None:
        await self._session.execute(
            update(AuthSession)
            .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=now, revoked_reason=reason)
        )

    async def get_refresh_token(self, token_hash: str) -> RefreshToken | None:
        query = select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        return await self._session.scalar(query)

    async def use_refresh_token(self, token_id: uuid.UUID, now: datetime) -> bool:
        """Mark the token used. False if it had been used before.

        Checking and marking happen in one statement, so two requests cannot both succeed.
        """
        statement = (
            update(RefreshToken)
            .where(RefreshToken.id == token_id, RefreshToken.used_at.is_(None))
            .values(used_at=now)
            .returning(RefreshToken.id)
        )
        return await self._session.scalar(statement) is not None

    async def get_one_time_token(
        self, token_hash: str, purpose: TokenPurpose
    ) -> OneTimeToken | None:
        query = select(OneTimeToken).where(
            OneTimeToken.token_hash == token_hash, OneTimeToken.purpose == purpose
        )
        return await self._session.scalar(query)

    async def use_one_time_token(self, token_id: uuid.UUID, now: datetime) -> bool:
        """Mark the token used. False if it was already used, has expired or is gone.

        Checking and marking happen in one statement, so two requests cannot both succeed.
        """
        statement = (
            update(OneTimeToken)
            .where(
                OneTimeToken.id == token_id,
                OneTimeToken.used_at.is_(None),
                OneTimeToken.expires_at > now,
            )
            .values(used_at=now)
            .returning(OneTimeToken.id)
        )
        return await self._session.scalar(statement) is not None

    async def delete_unused_one_time_tokens(
        self, user_id: uuid.UUID, purpose: TokenPurpose
    ) -> None:
        """Make sure only the newest email works."""
        await self._session.execute(
            delete(OneTimeToken).where(
                OneTimeToken.user_id == user_id,
                OneTimeToken.purpose == purpose,
                OneTimeToken.used_at.is_(None),
            )
        )

    async def delete_expired_sessions(self, now: datetime) -> int:
        """Delete finished sessions with their refresh tokens (ON DELETE CASCADE).

        A used refresh token must stay for as long as its session: it is how theft is noticed.
        """
        deleted = await self._session.scalars(
            delete(AuthSession).where(AuthSession.expires_at <= now).returning(AuthSession.id)
        )
        return len(deleted.all())

    async def delete_expired_one_time_tokens(self, now: datetime) -> int:
        deleted = await self._session.scalars(
            delete(OneTimeToken).where(OneTimeToken.expires_at <= now).returning(OneTimeToken.id)
        )
        return len(deleted.all())
