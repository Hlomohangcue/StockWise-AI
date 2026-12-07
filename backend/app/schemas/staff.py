"""Owner-only staff lifecycle request and response schemas."""

from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StaffCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=320)
    initial_password: str = Field(min_length=12, max_length=128)
    must_change_password: bool = True


class StaffStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class OwnershipTransferRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_user_id: int = Field(gt=0)
    current_password: str = Field(max_length=128)


class StaffAccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: int
    email: str
    role: str
    is_active: bool
    must_change_password: bool
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def timestamps_are_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class StaffListResponse(BaseModel):
    items: list[StaffAccountResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
