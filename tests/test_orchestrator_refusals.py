from __future__ import annotations

from datetime import date

from agent.orchestrator import build_plan_from_text
from agent.schemas import Refusal


def test_refuse_missing_patient() -> None:
    r = build_plan_from_text("Schedule a cardiology follow-up next week", today=date(2025, 12, 19))
    assert isinstance(r, Refusal)
    assert r.reason_code == "MISSING_PATIENT_NAME"


def test_refuse_missing_specialty() -> None:
    r = build_plan_from_text("Schedule a follow-up for patient Ravi Kumar next week", today=date(2025, 12, 19))
    assert isinstance(r, Refusal)
    assert r.reason_code == "MISSING_SPECIALTY"
