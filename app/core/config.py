"""Application settings, read from environment variables and validated at startup."""

from functools import lru_cache
from typing import Annotated, Literal, Self

from pydantic import Field, PostgresDsn, RedisDsn, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# scheme://host[:port] and nothing after it, exactly as a browser sends it. This also refuses
# "*", which would let every website call the API.
Origin = Annotated[str, Field(pattern=r"^https?://[^/*\s]+$")]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",  # .env also holds variables meant for Docker Compose
        hide_input_in_errors=True,  # a rejected secret must not appear in the error message
    )

    environment: Literal["development", "test", "production"] = "development"
    database_url: PostgresDsn
    # HS256 needs a key of at least 32 bytes (RFC 7518, section 3.2). PyJWT only warns.
    jwt_secret_key: Annotated[SecretStr, Field(min_length=32)]

    redis_url: RedisDsn
    # Websites whose JavaScript may call this API. Written as a JSON list.
    cors_origins: list[Origin] = []

    # Where the links in emails point. The page there calls this API.
    frontend_url: str = "http://localhost:3000"
    email_from: str = "AuthCore <no-reply@example.com>"
    smtp_host: str = "127.0.0.1"
    smtp_port: int = 1025
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = True  # encrypted unless switched off for a local test inbox

    @model_validator(mode="after")
    def _check_production(self) -> Self:
        """Refuse settings that are fine on a laptop but dangerous or useless in production."""
        if self.environment != "production":
            return self
        problems = [
            f"{name.upper()} must be set"
            for name in ("frontend_url", "email_from", "smtp_host")
            if name not in self.model_fields_set  # still the default for development
        ]
        if not self.frontend_url.startswith("https://"):
            problems.append("FRONTEND_URL must use https, because the links carry tokens")
        if any(not origin.startswith("https://") for origin in self.cors_origins):
            problems.append("CORS_ORIGINS must use https")
        if not self.smtp_starttls:
            problems.append("SMTP_STARTTLS must be true, because emails carry tokens")
        if problems:
            raise ValueError("; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    """Read the settings once and reuse the same object afterwards."""
    return Settings()
