import uuid

from sqlalchemy import func, select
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
        """Load the user and lock the row: others wait until this transaction ends.

        populate_existing matters. If this session has loaded the user before, SQLAlchemy
        would otherwise lock the row but keep the old values in the object.
        """
        return await self._session.get(User, user_id, with_for_update=True, populate_existing=True)

    async def get_by_email(self, email: str) -> User | None:
        query = select(User).where(User.email == normalize_email(email))
        return await self._session.scalar(query)

    async def get_by_email_for_update(self, email: str) -> User | None:
        """Like get_by_email, but lock the row as get_for_update does."""
        query = (
            select(User)
            .where(User.email == normalize_email(email))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return await self._session.scalar(query)

    async def list_page(self, *, limit: int, offset: int) -> list[User]:
        # The id settles ties. Without it, users created at the same moment could change
        # places between two pages, and one of them would never be shown.
        query = select(User).order_by(User.created_at, User.id).limit(limit).offset(offset)
        return list(await self._session.scalars(query))

    async def count(self) -> int:
        return await self._session.scalar(select(func.count()).select_from(User)) or 0

    async def add(self, user: User) -> None:
        """Send the INSERT now, so a duplicate email raises IntegrityError here."""
        self._session.add(user)
        await self._session.flush()

    async def delete(self, user: User) -> None:
        """Delete the user. The database removes their sessions and tokens (ON DELETE CASCADE)."""
        await self._session.delete(user)
        await self._session.flush()
