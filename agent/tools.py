from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from agent.schemas import (
    Appointment,
    DateRange,
    InsuranceEligibility,
    Patient,
    PatientSearchBundle,
    Slot,
    SlotSearchRequest,
    SlotSearchResponse,
    ToolCallError,
)


class SearchPatientArgs(BaseModel):
    given_name: str = Field(min_length=1)
    family_name: str = Field(min_length=1)
    dry_run: bool = False


class CheckInsuranceArgs(BaseModel):
    insurance_id: str = Field(min_length=1)
    dry_run: bool = False


class FindSlotsArgs(BaseModel):
    specialty: str = Field(min_length=1)
    date_range: dict[str, str]
    dry_run: bool = False


class BookAppointmentArgs(BaseModel):
    patient_id: str = Field(min_length=1)
    slot_id: str = Field(min_length=1)
    idempotency_key: str | None = None
    dry_run: bool = False


ToolName = Literal[
    "search_patient",
    "check_insurance_eligibility",
    "find_available_slots",
    "book_appointment",
]


@dataclass(frozen=True)
class ToolSpec:
    name: ToolName
    description: str
    json_schema: dict[str, Any]
    required_roles: set[str]


def _model_schema(model: type[BaseModel]) -> dict[str, Any]:
    # Pydantic v2 JSON schema
    return model.model_json_schema()


TOOL_SPECS: dict[ToolName, ToolSpec] = {
    "search_patient": ToolSpec(
        name="search_patient",
        description="Find patient by full name (FHIR Patient search).",
        json_schema=_model_schema(SearchPatientArgs),
        required_roles={"clinician", "admin", "front_desk"},
    ),
    "check_insurance_eligibility": ToolSpec(
        name="check_insurance_eligibility",
        description="Verify insurance eligibility by insurance_id.",
        json_schema=_model_schema(CheckInsuranceArgs),
        required_roles={"clinician", "admin"},
    ),
    "find_available_slots": ToolSpec(
        name="find_available_slots",
        description="Find available appointment slots within a date range.",
        json_schema=_model_schema(FindSlotsArgs),
        required_roles={"clinician", "admin", "front_desk"},
    ),
    "book_appointment": ToolSpec(
        name="book_appointment",
        description="Book appointment for patient using a slot_id.",
        json_schema=_model_schema(BookAppointmentArgs),
        required_roles={"clinician", "admin"},
    ),
}


def hash_identifier(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


class BackendClient:
    def __init__(self, base_url: str, timeout_s: float = 10.0):
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_s

    async def search_patient(self, args: SearchPatientArgs) -> PatientSearchBundle | ToolCallError:
        url = f"{self._base_url}/fhir/Patient"
        params = {"given": args.given_name, "family": args.family_name}
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                r = await client.get(url, params=params)
            if r.status_code >= 400:
                return ToolCallError(
                    error_code="BACKEND_ERROR",
                    message=f"search_patient failed: {r.status_code}",
                    retryable=r.status_code >= 500,
                    details={"status_code": r.status_code, "body": r.text},
                )
            return PatientSearchBundle.model_validate(r.json())
        except Exception as e:  # noqa: BLE001
            return ToolCallError(
                error_code="BACKEND_UNREACHABLE",
                message=f"search_patient exception: {type(e).__name__}",
                retryable=True,
                details={"error": str(e)},
            )

    async def check_insurance_eligibility(
        self, args: CheckInsuranceArgs
    ) -> InsuranceEligibility | ToolCallError:
        url = f"{self._base_url}/insurance/{args.insurance_id}"
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                r = await client.get(url)
            if r.status_code >= 400:
                return ToolCallError(
                    error_code="BACKEND_ERROR",
                    message=f"check_insurance_eligibility failed: {r.status_code}",
                    retryable=r.status_code >= 500,
                    details={"status_code": r.status_code, "body": r.text},
                )
            return InsuranceEligibility.model_validate(r.json())
        except Exception as e:  # noqa: BLE001
            return ToolCallError(
                error_code="BACKEND_UNREACHABLE",
                message=f"check_insurance_eligibility exception: {type(e).__name__}",
                retryable=True,
                details={"error": str(e)},
            )

    async def find_available_slots(self, args: FindSlotsArgs) -> SlotSearchResponse | ToolCallError:
        url = f"{self._base_url}/slots/search"
        try:
            payload = SlotSearchRequest(
                specialty=args.specialty,
                date_range=DateRange(
                    start=date.fromisoformat(args.date_range["start"]),
                    end=date.fromisoformat(args.date_range["end"]),
                ),
            ).model_dump(mode="json")
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                r = await client.post(url, json=payload)
            if r.status_code >= 400:
                return ToolCallError(
                    error_code="BACKEND_ERROR",
                    message=f"find_available_slots failed: {r.status_code}",
                    retryable=r.status_code >= 500,
                    details={"status_code": r.status_code, "body": r.text},
                )
            return SlotSearchResponse.model_validate(r.json())
        except Exception as e:  # noqa: BLE001
            return ToolCallError(
                error_code="BACKEND_UNREACHABLE",
                message=f"find_available_slots exception: {type(e).__name__}",
                retryable=True,
                details={"error": str(e)},
            )

    async def book_appointment(self, args: BookAppointmentArgs) -> Appointment | ToolCallError:
        if args.dry_run:
            return Appointment(
                appointmentId="APT-DRYRUN",
                patientId=args.patient_id,
                specialty="DRY_RUN",
                time=datetime(2099, 12, 31, 9, 0, tzinfo=timezone.utc),
            )

        url = f"{self._base_url}/appointments/book"
        try:
            payload = {
                "patient_id": args.patient_id,
                "slot_id": args.slot_id,
                "idempotency_key": args.idempotency_key,
            }
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                r = await client.post(url, json=payload)
            if r.status_code >= 400:
                return ToolCallError(
                    error_code="BACKEND_ERROR",
                    message=f"book_appointment failed: {r.status_code}",
                    retryable=r.status_code >= 500,
                    details={"status_code": r.status_code, "body": r.text},
                )
            body = r.json()
            if "appointment" in body:
                return Appointment.model_validate(body["appointment"])
            return Appointment.model_validate(body)
        except Exception as e:  # noqa: BLE001
            return ToolCallError(
                error_code="BACKEND_UNREACHABLE",
                message=f"book_appointment exception: {type(e).__name__}",
                retryable=True,
                details={"error": str(e)},
            )
