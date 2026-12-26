"""The text of every email we send."""

from app.core.email import Email


def verification_email(to: str, token: str, frontend_url: str) -> Email:
    return Email(
        to=to,
        subject="Confirm your email address",
        body=(
            "Welcome to AuthCore. Confirm your email address within 24 hours:\n\n"
            f"{frontend_url}/verify-email?token={token}\n\n"
            "If you did not sign up, ignore this email and do not open the link.\n"
        ),
    )


def password_reset_email(to: str, token: str, frontend_url: str) -> Email:
    return Email(
        to=to,
        subject="Reset your password",
        body=(
            "Choose a new password within 30 minutes:\n\n"
            f"{frontend_url}/reset-password?token={token}\n\n"
            "If you did not ask for this, ignore this email. Your password is unchanged.\n"
        ),
    )


def password_changed_email(to: str) -> Email:
    return Email(
        to=to,
        subject="Your password was changed",
        body=(
            "The password of your account was just changed, and every device was logged out.\n\n"
            "If it was not you, reset your password now and check who can read this inbox.\n"
        ),
    )


def account_deleted_email(to: str) -> Email:
    return Email(
        to=to,
        subject="Your account was deleted",
        body=(
            "Your account and all of its data were just deleted, as requested.\n\n"
            "If it was not you, someone knew your password. Change it wherever else you use it.\n"
        ),
    )


def account_exists_email(to: str) -> Email:
    return Email(
        to=to,
        subject="You already have an account",
        body=(
            "Someone tried to sign up with this email address, which already has an account.\n\n"
            "If it was you, log in, or reset your password if you forgot it.\n"
            "If it was not you, there is nothing to do. Your account is unchanged.\n"
        ),
    )
