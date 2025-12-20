from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid4, uuid5

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field


UTC = timezone.utc
NAMESPACE = UUID("2f2c9a41-6f4d-4c8f-8dbe-9d98d1abf4d2")


class HumanName(BaseModel):
    given: str
    family: str


class Patient(BaseModel):
    resourceType: Literal["Patient"] = "Patient"
    id: str
    name: HumanName
    birthDate: date
    insuranceId: str


class BundleEntry(BaseModel):
    resource: Patient


class PatientSearchBundle(BaseModel):
    resourceType: Literal["Bundle"] = "Bundle"
    type: Literal["searchset"] = "searchset"
    total: int
    entry: list[BundleEntry]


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


class BookAppointmentRequest(BaseModel):
    patient_id: str
    slot_id: str
    idempotency_key: str | None = None


class Appointment(BaseModel):
    resourceType: Literal["Appointment"] = "Appointment"
    appointmentId: str
    patientId: str
    specialty: str
    time: datetime
    status: Literal["confirmed"] = "confirmed"


class BookAppointmentResponse(BaseModel):
    appointment: Appointment


@dataclass(frozen=True)
class _PatientRow:
    patient: Patient


@dataclass(frozen=True)
class _SlotRow:
    slot: Slot


app = FastAPI(title="Mock Clinical APIs", version="0.1.0")


# In-memory data (deterministic for demo)
PATIENTS: list[_PatientRow] = [
    _PatientRow(
        patient=Patient(
            id="PAT-1021",
            name=HumanName(given="Ravi", family="Kumar"),
            birthDate=date(1987, 5, 14),
            insuranceId="INS-9001",
        )
    ),
    # Similar name (not an exact match) to demonstrate near-collisions without ambiguity.
    _PatientRow(
        patient=Patient(
            id="PAT-2044",
            name=HumanName(given="Ravi", family="Kumari"),
            birthDate=date(1991, 11, 2),
            insuranceId="INS-9002",
        )
    ),
    _PatientRow(
        patient=Patient(
            id="PAT-3300",
            name=HumanName(given="Asha", family="Patel"),
            birthDate=date(1979, 1, 22),
            insuranceId="INS-7711",
        )
    ),
]


INSURANCE: dict[str, InsuranceEligibility] = {
    "INS-9001": InsuranceEligibility(
        insuranceId="INS-9001",
        eligible=True,
        plan="Gold Plus",
        validUntil=date(2026, 6, 30),
    ),
    "INS-9002": InsuranceEligibility(
        insuranceId="INS-9002",
        eligible=False,
        plan="Silver Basic",
        validUntil=date(2025, 10, 31),
    ),
    "INS-7711": InsuranceEligibility(
        insuranceId="INS-7711",
        eligible=True,
        plan="Employer PPO",
        validUntil=date(2026, 1, 15),
    ),
}


# Slots + bookings are mutable
SLOTS: dict[str, _SlotRow] = {}
BOOKED_SLOT_IDS: set[str] = set()
IDEMPOTENCY_INDEX: dict[str, Appointment] = {}


def _now_utc() -> datetime:
    return datetime.now(tz=UTC)


def _mk_slot_id(specialty: str, start: datetime) -> str:
    return f"SLT-{uuid5(NAMESPACE, f'{specialty}|{start.isoformat()}').hex[:10].upper()}"


def _seed_slots_if_needed() -> None:
    if SLOTS:
        return

    # Seed with rolling 14 days of simple slots (09:00, 11:00, 14:00) UTC
    today = _now_utc().date()
    specialties = ["Cardiology", "Neurology", "Dermatology"]
    slot_times = [time(9, 0), time(11, 0), time(14, 0)]

    for day_offset in range(0, 14):
        d = today + timedelta(days=day_offset)
        for specialty in specialties:
            for t in slot_times:
                start = datetime.combine(d, t, tzinfo=UTC)
                end = start + timedelta(minutes=30)
                slot_id = _mk_slot_id(specialty, start)
                SLOTS[slot_id] = _SlotRow(
                    slot=Slot(
                        slotId=slot_id,
                        specialty=specialty,
                        startTime=start,
                        endTime=end,
                    )
                )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/fhir/Patient", response_model=PatientSearchBundle)
def fhir_search_patient(
    given: str = Query(..., min_length=1),
    family: str = Query(..., min_length=1),
) -> PatientSearchBundle:
    matches = [
        row.patient
        for row in PATIENTS
        if row.patient.name.given.lower() == given.lower()
        and row.patient.name.family.lower() == family.lower()
    ]

    return PatientSearchBundle(
        total=len(matches),
        entry=[BundleEntry(resource=p) for p in matches],
    )


@app.get("/insurance/{insurance_id}", response_model=InsuranceEligibility)
def insurance_eligibility(insurance_id: str) -> InsuranceEligibility:
    if insurance_id not in INSURANCE:
        raise HTTPException(status_code=404, detail="insurance_not_found")
    return INSURANCE[insurance_id]


@app.post("/slots/search", response_model=SlotSearchResponse)
def slots_search(req: SlotSearchRequest) -> SlotSearchResponse:
    _seed_slots_if_needed()

    start_dt = datetime.combine(req.date_range.start, time(0, 0), tzinfo=UTC)
    end_dt = datetime.combine(req.date_range.end, time(23, 59, 59), tzinfo=UTC)

    specialty_norm = req.specialty.strip().lower()
    slots = [
        row.slot
        for row in SLOTS.values()
        if row.slot.specialty.lower() == specialty_norm
        and start_dt <= row.slot.startTime <= end_dt
        and row.slot.slotId not in BOOKED_SLOT_IDS
    ]

    slots.sort(key=lambda s: s.startTime)
    return SlotSearchResponse(slots=slots)


@app.post("/appointments/book", response_model=BookAppointmentResponse)
def book_appointment(req: BookAppointmentRequest) -> BookAppointmentResponse:
    _seed_slots_if_needed()

    if req.idempotency_key and req.idempotency_key in IDEMPOTENCY_INDEX:
        return BookAppointmentResponse(appointment=IDEMPOTENCY_INDEX[req.idempotency_key])

    patient = next((row.patient for row in PATIENTS if row.patient.id == req.patient_id), None)
    if patient is None:
        raise HTTPException(status_code=404, detail="patient_not_found")

    slot_row = SLOTS.get(req.slot_id)
    if slot_row is None:
        raise HTTPException(status_code=404, detail="slot_not_found")

    if req.slot_id in BOOKED_SLOT_IDS:
        raise HTTPException(status_code=409, detail="slot_already_booked")

    BOOKED_SLOT_IDS.add(req.slot_id)

    appointment = Appointment(
        appointmentId=f"APT-{uuid4().hex[:8].upper()}",
        patientId=patient.id,
        specialty=slot_row.slot.specialty,
        time=slot_row.slot.startTime,
    )

    if req.idempotency_key:
        IDEMPOTENCY_INDEX[req.idempotency_key] = appointment

    return BookAppointmentResponse(appointment=appointment)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8001)
