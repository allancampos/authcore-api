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
