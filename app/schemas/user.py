import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, EmailStr, StringConstraints

from app.models import Role
from app.schemas.base import ExistingPassword, NewPassword, RequestModel

FullName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=100,
        pattern=r"^[^\x00-\x1f\x7f]*$",  # no control characters: PostgreSQL rejects \x00
    ),
]


class UserResponse(BaseModel):
    """What the API shows about a user. The password hash is not listed, so it never leaks."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str
    role: Role
    created_at: datetime


class UpdateProfileRequest(RequestModel):
    full_name: FullName


class ChangePasswordRequest(RequestModel):
    current_password: ExistingPassword
    new_password: NewPassword


class DeleteAccountRequest(RequestModel):
    current_password: ExistingPassword


class AdminUserResponse(UserResponse):
    email_verified_at: datetime | None


class UserPageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    items: list[AdminUserResponse]
    total: int


class ChangeRoleRequest(RequestModel):
    role: Role
