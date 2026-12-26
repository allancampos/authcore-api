"""Application settings, read from environment variables and validated at startup."""

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, PostgresDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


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


@lru_cache
def get_settings() -> Settings:
    """Read the settings once and reuse the same object afterwards."""
    return Settings()
