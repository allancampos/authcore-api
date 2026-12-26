from email.message import EmailMessage
from typing import Any

import aiosmtplib
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.email import Email, SmtpEmailSender, deliver

EMAIL = Email(to="ana@example.com", subject="Hello", body="A secret token\n")


async def test_smtp_sender_builds_the_message_and_uses_the_settings(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[EmailMessage, dict[str, Any]]] = []

    async def fake_send(message: EmailMessage, **options: Any) -> None:
        calls.append((message, options))

    monkeypatch.setattr(aiosmtplib, "send", fake_send)
    settings = settings.model_copy(
        update={"smtp_username": "mailer", "smtp_password": SecretStr("smtp-password")}
    )

    await SmtpEmailSender(settings).send(EMAIL)

    [(message, options)] = calls
    assert message["From"] == settings.email_from
    assert message["To"] == "ana@example.com"
    assert message["Subject"] == "Hello"
    assert message.get_content() == "A secret token\n"
    assert options["password"] == "smtp-password"
    assert options["start_tls"] is True


async def test_failed_delivery_is_logged_without_personal_data(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class BrokenSender:
        async def send(self, email: Email) -> None:
            raise ConnectionError("mail server is down")

    await deliver(BrokenSender(), EMAIL)

    assert "Could not send the email 'Hello'" in caplog.text
    assert "ana@example.com" not in caplog.text
    assert "secret token" not in caplog.text
