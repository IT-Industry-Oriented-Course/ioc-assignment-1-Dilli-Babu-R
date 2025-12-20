from __future__ import annotations

from dataclasses import dataclass

from agent.schemas import InsuranceEligibility, Patient, Refusal
from agent.tools import TOOL_SPECS, ToolName


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    refusal: Refusal | None = None


def check_role_allowed(role: str, tool_name: ToolName) -> PolicyDecision:
    spec = TOOL_SPECS[tool_name]
    if role not in spec.required_roles:
        return PolicyDecision(
            allowed=False,
            refusal=Refusal(
                reason="Role not permitted for requested action",
                reason_code="ROLE_NOT_ALLOWED",
                required_action="Use an account with sufficient privileges",
            ),
        )
    return PolicyDecision(allowed=True)


def check_patient_ambiguity(patients: list[Patient]) -> PolicyDecision:
    if len(patients) == 0:
        return PolicyDecision(
            allowed=False,
            refusal=Refusal(
                reason="No matching patient found",
                reason_code="PATIENT_NOT_FOUND",
                required_action="Provide correct patient name or patient ID",
            ),
        )

    if len(patients) > 1:
        return PolicyDecision(
            allowed=False,
            refusal=Refusal(
                reason="Multiple matching patients found",
                reason_code="AMBIGUOUS_PATIENT",
                required_action="Provide DOB or patient ID",
            ),
        )

    return PolicyDecision(allowed=True)


def check_insurance_required(elig: InsuranceEligibility) -> PolicyDecision:
    if not elig.eligible:
        return PolicyDecision(
            allowed=False,
            refusal=Refusal(
                reason="Insurance not eligible; booking blocked by policy",
                reason_code="INSURANCE_INELIGIBLE",
                required_action="Resolve eligibility or choose self-pay workflow",
            ),
        )
    return PolicyDecision(allowed=True)
