"""Sending email. The rest of the app depends on EmailSender, not on SMTP."""

import logging
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Protocol

import aiosmtplib

from app.core.config import Settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    body: str


class EmailSender(Protocol):
    """Anything with this method will do. No inheritance is needed."""

    async def send(self, email: Email) -> None: ...


class SmtpEmailSender:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def send(self, email: Email) -> None:
        message = EmailMessage()
        message["From"] = self._settings.email_from
        message["To"] = email.to
        message["Subject"] = email.subject
        message.set_content(email.body)

        password = self._settings.smtp_password
        await aiosmtplib.send(
            message,
            hostname=self._settings.smtp_host,
            port=self._settings.smtp_port,
            username=self._settings.smtp_username,
            password=password.get_secret_value() if password else None,
            start_tls=self._settings.smtp_starttls,
            timeout=10,
        )


async def deliver(sender: EmailSender, email: Email) -> None:
    """Send an email after the response has gone out, when nobody is left to tell."""
    try:
        await sender.send(email)
    except Exception:
        # Log the subject only. The address is personal data and the body holds a token.
        logger.exception("Could not send the email %r", email.subject)
