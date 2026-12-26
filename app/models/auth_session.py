import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, text_enum
from app.models.user import User


class RevocationReason(StrEnum):
    LOGOUT = "logout"
    TOKEN_REUSE = "token_reuse"  # noqa: S105 (a reason, not a password)
    PASSWORD_CHANGE = "password_change"  # noqa: S105
    PASSWORD_RESET = "password_reset"  # noqa: S105


class AuthSession(Base):
    """One login. Revoking it ends every token that belongs to it."""

    __tablename__ = "auth_sessions"
    __table_args__ = (
        CheckConstraint(
            "(revoked_at IS NULL) = (revoked_reason IS NULL)", name="revocation_is_complete"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    revoked_reason: Mapped[RevocationReason | None] = mapped_column(
        text_enum(RevocationReason, name="revoked_reason", length=30)
    )

    # lazy="raise" turns a forgotten eager load into a clear error at the line that caused it.
    user: Mapped[User] = relationship(lazy="raise")
