"""The rules for registering, verifying an email address, logging in and checking a token."""

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.email import Email
from app.core.exceptions import (
    InvalidCredentialsError,
    InvalidOneTimeTokenError,
    NotAuthenticatedError,
)
from app.core.security import (
    ACCESS_TOKEN_LIFETIME,
    AccessTokenClaims,
    create_access_token,
    generate_token,
    hash_password,
    hash_token,
    read_access_token,
    utc_now,
    verify_password,
)
from app.models import AuthSession, OneTimeToken, RefreshToken, TokenPurpose, User
from app.repositories.token_repository import TokenRepository
from app.repositories.user_repository import UserRepository
from app.services.emails import account_exists_email, verification_email

VERIFY_EMAIL_LIFETIME = timedelta(hours=24)
REFRESH_TOKEN_LIFETIME = timedelta(days=7)
SESSION_LIFETIME = timedelta(days=30)


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int  # seconds until the access token expires


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._users = UserRepository(session)
        self._tokens = TokenRepository(session)
        self._jwt_secret = settings.jwt_secret_key.get_secret_value()
        self._frontend_url = settings.frontend_url

    async def register(self, *, email: str, password: str, full_name: str) -> Email:
        """Create an unverified account and return the email to send.

        The caller gets an email in every case, and only its recipient learns whether the
        address already had an account.
        """
        # Hash first, even if the result is not needed, so both cases take similar time.
        password_hash = await hash_password(password)

        # The lock matters. Without it, a verification finishing at this moment could be
        # followed by our update, giving the verified account a stranger's password.
        user = await self._users.get_by_email_for_update(email)
        if user is None:
            user = User(email=email, password_hash=password_hash, full_name=full_name)
            try:
                await self._users.add(user)
            except IntegrityError:
                # Another request registered this address after our check.
                await self._session.rollback()
                return account_exists_email(email)
        elif user.email_verified_at is not None:
            return account_exists_email(user.email)
        else:
            # Never verified, so nobody has proved they own the address: start over.
            user.password_hash = password_hash
            user.full_name = full_name
            await self._tokens.delete_unused_one_time_tokens(user.id, TokenPurpose.VERIFY_EMAIL)

        token = generate_token()
        await self._tokens.add(
            OneTimeToken(
                user_id=user.id,
                purpose=TokenPurpose.VERIFY_EMAIL,
                token_hash=hash_token(token),
                expires_at=utc_now() + VERIFY_EMAIL_LIFETIME,
            )
        )
        await self._session.commit()
        return verification_email(user.email, token, self._frontend_url)

    async def verify_email(self, token: str) -> None:
        now = utc_now()
        record = await self._tokens.get_one_time_token(hash_token(token), TokenPurpose.VERIFY_EMAIL)
        if record is None:
            raise InvalidOneTimeTokenError

        # Lock the user before touching the token, in the same order as register().
        # Taking locks in different orders is how deadlocks happen.
        user = await self._users.get_for_update(record.user_id)
        if user is None or not await self._tokens.use_one_time_token(record.id, now):
            raise InvalidOneTimeTokenError

        user.email_verified_at = now
        await self._session.commit()

    async def login(self, *, email: str, password: str) -> TokenPair:
        user = await self._users.get_by_email(email)
        password_is_right = await verify_password(password, user.password_hash if user else None)
        # One error for every cause. Saying "not verified" would reveal that an account exists.
        if user is None or not password_is_right or user.email_verified_at is None:
            raise InvalidCredentialsError

        now = utc_now()
        auth_session = AuthSession(user_id=user.id, expires_at=now + SESSION_LIFETIME)
        await self._tokens.add(auth_session)
        refresh_token = generate_token()
        await self._tokens.add(
            RefreshToken(
                session_id=auth_session.id,
                token_hash=hash_token(refresh_token),
                expires_at=now + REFRESH_TOKEN_LIFETIME,
            )
        )
        await self._session.commit()

        claims = AccessTokenClaims(user_id=user.id, session_id=auth_session.id)
        return TokenPair(
            access_token=create_access_token(claims, secret=self._jwt_secret, now=now),
            refresh_token=refresh_token,
            expires_in=int(ACCESS_TOKEN_LIFETIME.total_seconds()),
        )

    async def authenticate(self, access_token: str) -> User:
        """Return the user behind an access token.

        The signature alone is not enough: the session must also still be active, which is
        what makes logging out take effect at once.
        """
        claims = read_access_token(access_token, secret=self._jwt_secret)
        auth_session = await self._tokens.get_active_session(claims.session_id, utc_now())
        if auth_session is None or auth_session.user_id != claims.user_id:
            raise NotAuthenticatedError
        return auth_session.user
