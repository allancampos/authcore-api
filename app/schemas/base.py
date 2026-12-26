"""Pieces that several request schemas share."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, SecretStr

# Length is what makes a password strong. NIST advises 15 characters when there is no second
# factor, and no rules about symbols. The maximum stops huge inputs from wasting CPU time.
NewPassword = Annotated[SecretStr, Field(min_length=15, max_length=128)]

# No minimum here: a short password is simply wrong, like any other wrong password.
ExistingPassword = Annotated[SecretStr, Field(max_length=128)]


class RequestModel(BaseModel):
    """Rejects unknown fields, so a request cannot smuggle in something like `role`."""

    model_config = ConfigDict(extra="forbid")
