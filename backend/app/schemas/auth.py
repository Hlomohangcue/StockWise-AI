"""Authentication request and safe identity response schemas."""

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=320)
    password: str = Field(max_length=1024)


class AuthenticatedUserResponse(BaseModel):
    user_id: int
    email: str
    role: str
    must_change_password: bool = False


class StaffPasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(max_length=128)
    new_password: str = Field(min_length=12, max_length=128)
    confirmation: str = Field(min_length=12, max_length=128)
