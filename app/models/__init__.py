"""Importing this package registers every table, which Alembic relies on."""

from app.models.auth_session import AuthSession, RevocationReason
from app.models.base import Base
from app.models.one_time_token import OneTimeToken, TokenPurpose
from app.models.refresh_token import RefreshToken
from app.models.user import Role, User

__all__ = [
    "AuthSession",
    "Base",
    "OneTimeToken",
    "RefreshToken",
    "RevocationReason",
    "Role",
    "TokenPurpose",
    "User",
]
