"""The rules for accounts, sessions and tokens."""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.email import Email
from app.core.exceptions import (
    InvalidCredentialsError,
    InvalidOneTimeTokenError,
    InvalidRefreshTokenError,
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
from app.models import (
    AuthSession,
    OneTimeToken,
    RefreshToken,
    RevocationReason,
    TokenPurpose,
    User,
)
from app.repositories.token_repository import TokenRepository
from app.repositories.user_repository import UserRepository
from app.services.emails import (
    account_exists_email,
    password_changed_email,
    password_reset_email,
    verification_email,
)

logger = logging.getLogger(__name__)

VERIFY_EMAIL_LIFETIME = timedelta(hours=24)
RESET_PASSWORD_LIFETIME = timedelta(minutes=30)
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
        self._frontend_url = settings.frontend_url.rstrip("/")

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
                return await self._account_exists(email)
        elif user.email_verified_at is not None:
            return await self._account_exists(user.email)
        else:
            # Never verified, so nobody has proved they own the address: start over.
            user.password_hash = password_hash
            user.full_name = full_name
            await self._tokens.delete_unused_one_time_tokens(user.id, TokenPurpose.VERIFY_EMAIL)

        token = await self._create_one_time_token(
            user, TokenPurpose.VERIFY_EMAIL, VERIFY_EMAIL_LIFETIME
        )
        await self._session.commit()
        return verification_email(user.email, token, self._frontend_url)

    async def _account_exists(self, email: str) -> Email:
        # End the transaction here. It would otherwise stay open until the email is sent, and
        # a slow mail server would keep the owner of this account from logging in.
        await self._session.rollback()
        return account_exists_email(email)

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
        checked_hash = user.password_hash if user else None
        password_is_right = await verify_password(password, checked_hash)
        # One error for every cause. Saying "not verified" would reveal that an account exists.
        if user is None or not password_is_right or user.email_verified_at is None:
            raise InvalidCredentialsError

        # Checking takes a while. If the password was reset meanwhile, the old one must not
        # open a session that the reset did not see. So lock the user and compare again.
        user = await self._users.get_for_update(user.id)
        if user is None or user.password_hash != checked_hash:
            raise InvalidCredentialsError

        now = utc_now()
        auth_session = AuthSession(user_id=user.id, expires_at=now + SESSION_LIFETIME)
        await self._tokens.add(auth_session)
        tokens = await self._issue_tokens(auth_session, now)
        await self._session.commit()
        return tokens

    async def refresh(self, refresh_token: str) -> TokenPair:
        """Exchange a refresh token for a new pair. Each refresh token works once.

        A second use means that two parties hold the same token, and one of them may have
        stolen it. We cannot tell which, so the session ends for both.
        """
        now = utc_now()
        record = await self._tokens.get_refresh_token(hash_token(refresh_token))
        if record is None:
            raise InvalidRefreshTokenError

        # Lock from parent to child (user, session, token), the order in which deleting a
        # user locks them too.
        auth_session = await self._tokens.get_session_for_update(record.session_id)
        if (
            auth_session is None
            or auth_session.revoked_at is not None
            or auth_session.expires_at <= now
        ):
            raise InvalidRefreshTokenError

        if record.used_at is None and record.expires_at <= now:
            raise InvalidRefreshTokenError

        if not await self._tokens.use_refresh_token(record.id, now):
            await self._tokens.revoke_session(auth_session.id, RevocationReason.TOKEN_REUSE, now)
            # Commit before raising. The error ends the request, which rolls back anything
            # uncommitted, and the thief's session would stay open.
            await self._session.commit()
            logger.warning("Refresh token reused, session %s revoked", auth_session.id)
            raise InvalidRefreshTokenError

        tokens = await self._issue_tokens(auth_session, now)
        await self._session.commit()
        return tokens

    async def logout(self, refresh_token: str) -> None:
        """End the session of this token. An unknown token is not an error: it is logged out."""
        record = await self._tokens.get_refresh_token(hash_token(refresh_token))
        if record is not None:
            await self._tokens.revoke_session(record.session_id, RevocationReason.LOGOUT, utc_now())
            await self._session.commit()

    async def forgot_password(self, email: str) -> Email | None:
        """Return the email to send, or None if there is no such account."""
        user = await self._users.get_by_email_for_update(email)
        if user is None:
            return None
        await self._tokens.delete_unused_one_time_tokens(user.id, TokenPurpose.RESET_PASSWORD)
        token = await self._create_one_time_token(
            user, TokenPurpose.RESET_PASSWORD, RESET_PASSWORD_LIFETIME
        )
        await self._session.commit()
        return password_reset_email(user.email, token, self._frontend_url)

    async def reset_password(self, *, token: str, new_password: str) -> Email:
        """Set a new password, end every session and return the email to send."""
        purpose = TokenPurpose.RESET_PASSWORD
        record = await self._tokens.get_one_time_token(hash_token(token), purpose)
        if record is None:
            raise InvalidOneTimeTokenError
        # Hash before locking, so the slow part does not keep others waiting for the row.
        password_hash = await hash_password(new_password)

        now = utc_now()
        user = await self._users.get_for_update(record.user_id)
        if user is None or not await self._tokens.use_one_time_token(record.id, now):
            raise InvalidOneTimeTokenError

        user.password_hash = password_hash
        # The token came from the user's inbox, so it also proves the address is theirs.
        user.email_verified_at = user.email_verified_at or now
        await self._tokens.revoke_all_sessions(user.id, RevocationReason.PASSWORD_RESET, now)
        for other_purpose in TokenPurpose:
            await self._tokens.delete_unused_one_time_tokens(user.id, other_purpose)
        await self._session.commit()
        return password_changed_email(user.email)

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

    async def _issue_tokens(self, auth_session: AuthSession, now: datetime) -> TokenPair:
        """Add a refresh token to the session. The caller commits."""
        refresh_token = generate_token()
        await self._tokens.add(
            RefreshToken(
                session_id=auth_session.id,
                token_hash=hash_token(refresh_token),
                # Refreshing never makes a session last longer than its 30 days.
                expires_at=min(now + REFRESH_TOKEN_LIFETIME, auth_session.expires_at),
            )
        )
        claims = AccessTokenClaims(user_id=auth_session.user_id, session_id=auth_session.id)
        return TokenPair(
            access_token=create_access_token(claims, secret=self._jwt_secret, now=now),
            refresh_token=refresh_token,
            expires_in=int(ACCESS_TOKEN_LIFETIME.total_seconds()),
        )

    async def _create_one_time_token(
        self, user: User, purpose: TokenPurpose, lifetime: timedelta
    ) -> str:
        """Store the hash and return the token itself. The caller commits."""
        token = generate_token()
        await self._tokens.add(
            OneTimeToken(
                user_id=user.id,
                purpose=purpose,
                token_hash=hash_token(token),
                expires_at=utc_now() + lifetime,
            )
        )
        return token
