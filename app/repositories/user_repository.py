import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.models.user import normalize_email


class UserRepository:
    """Every query about users. It never commits: the calling service decides when to."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, user_id: uuid.UUID) -> User | None:
        return await self._session.get(User, user_id)

    async def get_for_update(self, user_id: uuid.UUID) -> User | None:
        """Load the user and lock the row: others wait until this transaction ends."""
        return await self._session.get(User, user_id, with_for_update=True)

    async def get_by_email(self, email: str) -> User | None:
        query = select(User).where(User.email == normalize_email(email))
        return await self._session.scalar(query)

    async def get_by_email_for_update(self, email: str) -> User | None:
        """Like get_by_email, but lock the row as get_for_update does."""
        query = select(User).where(User.email == normalize_email(email)).with_for_update()
        return await self._session.scalar(query)

    async def add(self, user: User) -> None:
        """Send the INSERT now, so a duplicate email raises IntegrityError here."""
        self._session.add(user)
        await self._session.flush()

    async def delete(self, user: User) -> None:
        """Delete the user. The database removes their sessions and tokens (ON DELETE CASCADE)."""
        await self._session.delete(user)
        await self._session.flush()
