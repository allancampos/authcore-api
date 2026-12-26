"""Values that routes ask for in their parameters."""

from collections.abc import AsyncIterator, Awaitable, Callable
from ipaddress import IPv6Address, ip_address, ip_network
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.email import EmailSender
from app.core.exceptions import NotAuthenticatedError, PermissionDeniedError
from app.core.rate_limit import Limit, RateLimiter
from app.models import Role, User
from app.services.auth_service import AuthService
from app.services.user_service import UserService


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


def get_user_service(session: SessionDep) -> UserService:
    return UserService(session)


UserServiceDep = Annotated[UserService, Depends(get_user_service)]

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


async def require_admin(user: CurrentUserDep) -> User:
    """Protects a route: first the user must be signed in (401), then an admin (403)."""
    if user.role is not Role.ADMIN:
        raise PermissionDeniedError
    return user


AdminDep = Annotated[User, Depends(require_admin)]


def get_rate_limiter(request: Request) -> RateLimiter:
    limiter: RateLimiter = request.app.state.rate_limiter
    return limiter


RateLimiterDep = Annotated[RateLimiter, Depends(get_rate_limiter)]


def client_address(request: Request) -> str:
    """The address that per-IP limits count.

    Never read X-Forwarded-For here: any client can write anything in it. Behind a proxy,
    tell Uvicorn which proxy to trust and it fills in request.client correctly.
    """
    host = request.client.host if request.client else "unknown"
    try:
        address = ip_address(host)
    except ValueError:
        return host
    if isinstance(address, IPv6Address):
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        # One customer usually gets a whole /64 network, so count it as one address.
        return str(ip_network((address, 64), strict=False))
    return host


def limit_by_ip(limit: Limit) -> Callable[..., Awaitable[None]]:
    """Build a dependency that applies this limit to the caller's address."""

    async def check(request: Request, limiter: RateLimiterDep) -> None:
        await limiter.check(limit, client_address(request))

    return check
