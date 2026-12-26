"""Values that routes ask for in their parameters."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.email import EmailSender
from app.core.exceptions import NotAuthenticatedError
from app.models import User
from app.services.auth_service import AuthService


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Open one database session for this request and close it afterwards.

    Closing rolls back anything uncommitted, so only an explicit commit saves changes.
    """
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with session_factory() as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_email_sender(request: Request) -> EmailSender:
    sender: EmailSender = request.app.state.email_sender
    return sender


EmailSenderDep = Annotated[EmailSender, Depends(get_email_sender)]


def get_auth_service(
    session: SessionDep, settings: Annotated[Settings, Depends(get_app_settings)]
) -> AuthService:
    return AuthService(session, settings)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]

# auto_error=False: we raise our own error, so a missing token looks like any other bad one.
bearer_scheme = HTTPBearer(auto_error=False, description="Paste the access token from login.")


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    auth_service: AuthServiceDep,
) -> User:
    """Protects a route: it runs only for a valid token whose session is still active."""
    if credentials is None:
        raise NotAuthenticatedError
    return await auth_service.authenticate(credentials.credentials)


CurrentUserDep = Annotated[User, Depends(get_current_user)]
