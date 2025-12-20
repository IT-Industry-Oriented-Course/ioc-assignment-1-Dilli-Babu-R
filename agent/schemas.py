from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class HumanName(BaseModel):
    given: str
    family: str


class Patient(BaseModel):
    resourceType: Literal["Patient"] = "Patient"
    id: str
    name: HumanName
    birthDate: date
    insuranceId: str


class PatientSearchBundleEntry(BaseModel):
    resource: Patient


class PatientSearchBundle(BaseModel):
    resourceType: Literal["Bundle"] = "Bundle"
    type: Literal["searchset"] = "searchset"
    total: int
    entry: list[PatientSearchBundleEntry] = Field(default_factory=list)


class InsuranceEligibility(BaseModel):
    insuranceId: str
    eligible: bool
    plan: str
    validUntil: date


class DateRange(BaseModel):
    start: date
    end: date


class Slot(BaseModel):
    slotId: str
    specialty: str
    startTime: datetime
    endTime: datetime


class SlotSearchRequest(BaseModel):
    specialty: str
    date_range: DateRange


class SlotSearchResponse(BaseModel):
    slots: list[Slot]


class Appointment(BaseModel):
    resourceType: Literal["Appointment"] = "Appointment"
    appointmentId: str
    patientId: str
    specialty: str
    time: datetime
    status: Literal["confirmed"] = "confirmed"


class ToolCallError(BaseModel):
    error_code: str
    message: str
    retryable: bool = False
    details: dict[str, object] | None = None


class Refusal(BaseModel):
    status: Literal["refused"] = "refused"
    reason: str
    reason_code: str
    required_action: str | None = None


class FinalResult(BaseModel):
    appointment: Appointment | None = None
    insurance: InsuranceEligibility | None = None
    trace_id: str
    status: Literal["ok", "refused", "error"]
    refusal: Refusal | None = None
    error: ToolCallError | None = None
