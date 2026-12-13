from datetime import date, datetime, timezone
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


_CONFIRMATION_DESCRIPTION = (
    "The caller must supply CONFIRM. This is not proof of patient consent; "
    "the AI-agent workflow must obtain explicit patient confirmation before "
    "calling a consequential operation."
)


class AppointmentCreate(BaseModel):
    doctor_id: UUID
    service_id: UUID
    starts_at: datetime
    confirmation: Literal["CONFIRM"] = Field(
        description=_CONFIRMATION_DESCRIPTION
    )

    @field_validator("starts_at")
    @classmethod
    def starts_at_must_be_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("starts_at must include a timezone offset")
        return value.astimezone(timezone.utc)


class AppointmentReschedule(BaseModel):
    starts_at: datetime
    confirmation: Literal["CONFIRM"] = Field(
        description=_CONFIRMATION_DESCRIPTION
    )

    @field_validator("starts_at")
    @classmethod
    def starts_at_must_be_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("starts_at must include a timezone offset")
        return value.astimezone(timezone.utc)


class AvailableSlot(BaseModel):
    starts_at: datetime
    ends_at: datetime


class AppointmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    patient_id: UUID
    doctor_id: UUID
    service_id: UUID
    starts_at: datetime
    ends_at: datetime
    status: str
    patient_note: str | None
    created_at: datetime
    updated_at: datetime


class AppointmentList(BaseModel):
    items: list[AppointmentRead]


class AvailableSlotList(BaseModel):
    clinic_date: date
    timezone: str
    items: list[AvailableSlot]
