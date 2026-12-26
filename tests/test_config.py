from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.email import SmtpEmailSender
from app.main import create_app

DATABASE_URL = "postgresql+asyncpg://user:pass@localhost/db"
REDIS_URL = "redis://localhost:6379/0"
GOOD_SECRET = "x" * 32


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Hide the developer's real variables and .env file from these tests."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.chdir(tmp_path)


def test_settings_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("REDIS_URL", REDIS_URL)
    monkeypatch.setenv("JWT_SECRET_KEY", GOOD_SECRET)

    settings = Settings()

    assert settings.environment == "development"
    assert str(settings.database_url) == DATABASE_URL
    assert settings.jwt_secret_key.get_secret_value() == GOOD_SECRET


def test_missing_settings_stop_the_app() -> None:
    with pytest.raises(ValidationError) as error:
        Settings()

    missing = {item["loc"][0] for item in error.value.errors()}
    assert missing == {"database_url", "redis_url", "jwt_secret_key"}


def test_short_secret_is_rejected_without_being_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("REDIS_URL", REDIS_URL)
    monkeypatch.setenv("JWT_SECRET_KEY", "hunter2")

    with pytest.raises(ValidationError) as error:
        Settings()

    assert "jwt_secret_key" in str(error.value)
    assert "hunter2" not in str(error.value)


def test_secret_is_masked_when_settings_are_printed(settings: Settings) -> None:
    assert settings.jwt_secret_key.get_secret_value() not in repr(settings)


def test_app_loads_its_own_settings_when_given_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """This is how Uvicorn starts the app."""
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("REDIS_URL", REDIS_URL)
    monkeypatch.setenv("JWT_SECRET_KEY", GOOD_SECRET)
    get_settings.cache_clear()

    app = create_app()

    assert isinstance(app.state.email_sender, SmtpEmailSender)
    assert app.state.settings.jwt_secret_key.get_secret_value() == GOOD_SECRET
    get_settings.cache_clear()


@pytest.mark.parametrize("origin", ["*", "https://*.example.com", "https://example.com/"])
def test_unsafe_or_mistyped_origin_is_rejected(
    monkeypatch: pytest.MonkeyPatch, origin: str
) -> None:
    """A trailing slash would never match what a browser sends, and fail silently."""
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("REDIS_URL", REDIS_URL)
    monkeypatch.setenv("JWT_SECRET_KEY", GOOD_SECRET)
    monkeypatch.setenv("CORS_ORIGINS", f'["{origin}"]')

    with pytest.raises(ValidationError, match="cors_origins"):
        Settings()


PRODUCTION = {
    "ENVIRONMENT": "production",
    "DATABASE_URL": DATABASE_URL,
    "REDIS_URL": REDIS_URL,
    "JWT_SECRET_KEY": GOOD_SECRET,
    "FRONTEND_URL": "https://app.example.com",
    "EMAIL_FROM": "AuthCore <no-reply@example.com>",
    "SMTP_HOST": "smtp.example.com",
}


def test_complete_production_settings_are_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in PRODUCTION.items():
        monkeypatch.setenv(name, value)

    assert Settings().environment == "production"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("FRONTEND_URL", "http://app.example.com"),
        ("CORS_ORIGINS", '["https://app.example.com", "http://app.example.com"]'),
        ("SMTP_STARTTLS", "false"),
        ("FRONTEND_URL", None),
        ("EMAIL_FROM", None),
        ("SMTP_HOST", None),
    ],
)
def test_production_refuses_development_settings(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str | None
) -> None:
    for key, good_value in PRODUCTION.items():
        monkeypatch.setenv(key, good_value)
    if value is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError, match=name) as error:
        Settings()

    assert GOOD_SECRET not in str(error.value)
