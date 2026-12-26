from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.schemas.base import ExistingPassword, NewPassword, RequestModel
from app.schemas.user import FullName


class RegisterRequest(RequestModel):
    email: EmailStr
    password: NewPassword
    full_name: FullName


class VerifyEmailRequest(RequestModel):
    token: Annotated[str, Field(max_length=200)]


class LoginRequest(RequestModel):
    email: EmailStr
    password: ExistingPassword


class RefreshTokenRequest(RequestModel):
    refresh_token: Annotated[str, Field(max_length=200)]


class ForgotPasswordRequest(RequestModel):
    email: EmailStr


class ResetPasswordRequest(RequestModel):
    token: Annotated[str, Field(max_length=200)]
    new_password: NewPassword


class MessageResponse(BaseModel):
    message: str


class TokenPairResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 (not a secret)
    expires_in: Annotated[int, Field(description="Seconds until the access token expires")]
