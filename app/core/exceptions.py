"""Errors raised by the business rules. They know nothing about HTTP."""


class AppError(Exception):
    """Base class, so one handler can turn all of these into responses."""


class InvalidCredentialsError(AppError):
    """Login failed. Deliberately does not say which part was wrong."""


class NotAuthenticatedError(AppError):
    """The access token is missing, invalid or expired, or its session has ended."""


class InvalidOneTimeTokenError(AppError):
    """An emailed token is unknown, expired or already used."""


class InvalidRefreshTokenError(AppError):
    """The refresh token is unknown, expired or already used, or its session has ended."""


class TooManyRequestsError(AppError):
    def __init__(self, *, retry_after: int) -> None:
        super().__init__(f"Try again in {retry_after} seconds")
        self.retry_after = retry_after


class WrongPasswordError(AppError):
    """A signed-in user entered the wrong current password."""


class PermissionDeniedError(AppError):
    """We know who the user is, and they may not do this."""


class UserNotFoundError(AppError):
    pass


class OwnRoleChangeError(AppError):
    """Admins cannot change their own role."""


class EmailNotVerifiedError(AppError):
    """Only an account with a verified address can become an admin."""
