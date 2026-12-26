from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr

from app.schemas.user import FullName

# Length is what makes a password strong. NIST advises 15 characters when there is no second
# factor, and no rules about symbols. The maximum stops huge inputs from wasting CPU time.
NewPassword = Annotated[SecretStr, Field(min_length=15, max_length=128)]


class RequestModel(BaseModel):
    """Rejects unknown fields, so a request cannot smuggle in something like `role`."""

    model_config = ConfigDict(extra="forbid")


class RegisterRequest(RequestModel):
    email: EmailStr
    password: NewPassword
    full_name: FullName


class VerifyEmailRequest(RequestModel):
    token: Annotated[str, Field(max_length=200)]


class LoginRequest(RequestModel):
    email: EmailStr
    # No minimum here: a short password is simply wrong, like any other wrong password.
    password: Annotated[SecretStr, Field(max_length=128)]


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
