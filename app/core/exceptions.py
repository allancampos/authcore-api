"""Errors raised by the business rules. They know nothing about HTTP."""


class AppError(Exception):
    """Base class, so one handler can turn all of these into responses."""


class InvalidCredentialsError(AppError):
    """Login failed. Deliberately does not say which part was wrong."""


class NotAuthenticatedError(AppError):
    """The access token is missing, invalid or expired, or its session has ended."""


class InvalidOneTimeTokenError(AppError):
    """An emailed token is unknown, expired or already used."""
