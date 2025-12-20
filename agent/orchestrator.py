from __future__ import annotations

import os
import sys
from datetime import date
from typing import Any, Literal, cast

from pydantic import BaseModel, Field

from agent.audit import AuditLogger
from agent.policies import (
    check_insurance_required,
    check_patient_ambiguity,
    check_role_allowed,
)
from agent.schemas import (
    Appointment,
    FinalResult,
    InsuranceEligibility,
    PatientSearchBundle,
    Refusal,
    SlotSearchResponse,
)
from agent.temporal import interpret_date_range
from agent.tools import BookAppointmentArgs, CheckInsuranceArgs, FindSlotsArgs, SearchPatientArgs, ToolCallError


ExecutionMode = Literal["dry-run", "commit", "shadow"]


class ToolGateway:
    async def __aenter__(self) -> "ToolGateway":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: object | None,
    ) -> None:
        return None

    async def search_patient(self, args: SearchPatientArgs) -> PatientSearchBundle | ToolCallError:  # pragma: no cover
        raise NotImplementedError

    async def check_insurance_eligibility(
        self, args: CheckInsuranceArgs
    ) -> InsuranceEligibility | ToolCallError:  # pragma: no cover
        raise NotImplementedError

    async def find_available_slots(self, args: FindSlotsArgs) -> SlotSearchResponse | ToolCallError:  # pragma: no cover
        raise NotImplementedError

    async def book_appointment(self, args: BookAppointmentArgs) -> Appointment | ToolCallError:  # pragma: no cover
        raise NotImplementedError


class HttpGateway(ToolGateway):
    def __init__(self, backend_base_url: str):
        from agent.tools import BackendClient

        self._client = BackendClient(backend_base_url)

    async def search_patient(self, args: SearchPatientArgs) -> PatientSearchBundle | ToolCallError:
        return await self._client.search_patient(args)

    async def check_insurance_eligibility(
        self, args: CheckInsuranceArgs
    ) -> InsuranceEligibility | ToolCallError:
        return await self._client.check_insurance_eligibility(args)

    async def find_available_slots(self, args: FindSlotsArgs) -> SlotSearchResponse | ToolCallError:
        return await self._client.find_available_slots(args)

    async def book_appointment(self, args: BookAppointmentArgs) -> Appointment | ToolCallError:
        return await self._client.book_appointment(args)


class McpGateway(ToolGateway):
    def __init__(self, command: str, args: list[str]):
        from agent.mcp_client import McpConfig, McpToolGateway

        self._gateway = McpToolGateway(McpConfig(command=command, args=args))

    async def __aenter__(self) -> "McpGateway":
        await self._gateway.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: object | None,
    ) -> None:
        await self._gateway.__aexit__(exc_type, exc, tb)

    @staticmethod
    def _extract_payload(payload: dict[str, Any], *, tool_name: str) -> dict[str, Any] | ToolCallError:
        if "error" in payload and isinstance(payload["error"], dict):
            return ToolCallError.model_validate(payload["error"])

        # Some MCP servers may wrap the actual payload.
        if "result" in payload and isinstance(payload["result"], dict):
            return payload["result"]

        # If we got a non-dict or unparseable response, treat it as a tool error.
        if "result_text" in payload or "result" in payload:
            return ToolCallError(
                error_code="MCP_BAD_RESPONSE",
                message=f"{tool_name} returned non-object payload",
                retryable=False,
                details={"payload": payload},
            )

        return payload

    async def search_patient(self, args: SearchPatientArgs) -> PatientSearchBundle | ToolCallError:
        raw = await self._gateway.call_tool("search_patient", args.model_dump(mode="json"))
        payload = self._extract_payload(raw, tool_name="search_patient")
        if isinstance(payload, ToolCallError):
            return payload
        try:
            return PatientSearchBundle.model_validate(payload)
        except Exception as e:  # noqa: BLE001
            return ToolCallError(
                error_code="MCP_BAD_RESPONSE",
                message=f"search_patient response validation failed: {type(e).__name__}",
                retryable=False,
                details={"payload": payload},
            )

    async def check_insurance_eligibility(
        self, args: CheckInsuranceArgs
    ) -> InsuranceEligibility | ToolCallError:
        raw = await self._gateway.call_tool(
            "check_insurance_eligibility", args.model_dump(mode="json")
        )
        payload = self._extract_payload(raw, tool_name="check_insurance_eligibility")
        if isinstance(payload, ToolCallError):
            return payload
        try:
            return InsuranceEligibility.model_validate(payload)
        except Exception as e:  # noqa: BLE001
            return ToolCallError(
                error_code="MCP_BAD_RESPONSE",
                message=f"check_insurance_eligibility response validation failed: {type(e).__name__}",
                retryable=False,
                details={"payload": payload},
            )

    async def find_available_slots(self, args: FindSlotsArgs) -> SlotSearchResponse | ToolCallError:
        raw = await self._gateway.call_tool("find_available_slots", args.model_dump(mode="json"))
        payload = self._extract_payload(raw, tool_name="find_available_slots")
        if isinstance(payload, ToolCallError):
            return payload
        try:
            return SlotSearchResponse.model_validate(payload)
        except Exception as e:  # noqa: BLE001
            return ToolCallError(
                error_code="MCP_BAD_RESPONSE",
                message=f"find_available_slots response validation failed: {type(e).__name__}",
                retryable=False,
                details={"payload": payload},
            )

    async def book_appointment(self, args: BookAppointmentArgs) -> Appointment | ToolCallError:
        raw = await self._gateway.call_tool("book_appointment", args.model_dump(mode="json"))
        payload = self._extract_payload(raw, tool_name="book_appointment")
        if isinstance(payload, ToolCallError):
            return payload
        try:
            return Appointment.model_validate(payload)
        except Exception as e:  # noqa: BLE001
            return ToolCallError(
                error_code="MCP_BAD_RESPONSE",
                message=f"book_appointment response validation failed: {type(e).__name__}",
                retryable=False,
                details={"payload": payload},
            )


class Plan(BaseModel):
    given_name: str = Field(min_length=1)
    family_name: str = Field(min_length=1)
    specialty: str = Field(min_length=1)
    date_range: dict[str, str]
    check_insurance: bool = True
    book: bool = True


def _refused(trace_id: str, refusal: Refusal) -> FinalResult:
    return FinalResult(trace_id=trace_id, status="refused", refusal=refusal)


async def run_workflow(
    *,
    user_request: str,
    role: str,
    execution_mode: ExecutionMode,
    backend_base_url: str,
    audit_log_path: str,
    plan: Plan,
) -> FinalResult:
    logger = AuditLogger(audit_log_path)
    trace_id = logger.new_trace_id()

    logger.log(
        trace_id=trace_id,
        actor_role=role,
        user_request=user_request,
        event_type="request_received",
        decision={"execution_mode": execution_mode},
    )

    use_mcp = os.getenv("USE_MCP", "0") in {"1", "true", "True"}
    if use_mcp:
        # Default: spawn our stdio MCP server (tool gateway).
        mcp_cmd = os.getenv("MCP_COMMAND", sys.executable)
        mcp_args_env = os.getenv("MCP_ARGS")
        mcp_args = mcp_args_env.split() if mcp_args_env else ["-m", "clinical_mcp.server"]
        gateway_obj: ToolGateway = McpGateway(mcp_cmd, mcp_args)
    else:
        gateway_obj = HttpGateway(backend_base_url)

    async with gateway_obj as gateway:
        # 1) search_patient
        d = check_role_allowed(role, "search_patient")
        if not d.allowed:
            logger.log(
                trace_id=trace_id,
                actor_role=role,
                user_request=user_request,
                event_type="policy_block",
                tool_name="search_patient",
                decision=d.refusal.model_dump() if d.refusal else None,
            )
            return _refused(trace_id, d.refusal)  # type: ignore[arg-type]

        sp_args = SearchPatientArgs(
            given_name=plan.given_name,
            family_name=plan.family_name,
            dry_run=(execution_mode == "dry-run"),
        )
        logger.log(
            trace_id=trace_id,
            actor_role=role,
            user_request=user_request,
            event_type="tool_call",
            tool_name="search_patient",
            arguments=sp_args.model_dump(mode="json"),
        )
        sp_res = await gateway.search_patient(sp_args)
        if isinstance(sp_res, ToolCallError):
            logger.log(
                trace_id=trace_id,
                actor_role=role,
                user_request=user_request,
                event_type="tool_error",
                tool_name="search_patient",
                result=sp_res.model_dump(mode="json"),
            )
            return FinalResult(trace_id=trace_id, status="error", error=sp_res)

        sp_res = cast(PatientSearchBundle, sp_res)
        patients = [e.resource for e in sp_res.entry]
        d = check_patient_ambiguity(patients)
        if not d.allowed:
            logger.log(
                trace_id=trace_id,
                actor_role=role,
                user_request=user_request,
                event_type="policy_block",
                tool_name="search_patient",
                result={"total": sp_res.total},
                decision=d.refusal.model_dump() if d.refusal else None,
            )
            return _refused(trace_id, d.refusal)  # type: ignore[arg-type]

        patient = patients[0]

        # 2) insurance
        insurance: InsuranceEligibility | None = None
        if plan.check_insurance:
            d = check_role_allowed(role, "check_insurance_eligibility")
            if not d.allowed:
                logger.log(
                    trace_id=trace_id,
                    actor_role=role,
                    user_request=user_request,
                    event_type="policy_block",
                    tool_name="check_insurance_eligibility",
                    decision=d.refusal.model_dump() if d.refusal else None,
                )
                return _refused(trace_id, d.refusal)  # type: ignore[arg-type]

            ci_args = CheckInsuranceArgs(
                insurance_id=patient.insuranceId,
                dry_run=(execution_mode == "dry-run"),
            )
            logger.log(
                trace_id=trace_id,
                actor_role=role,
                user_request=user_request,
                event_type="tool_call",
                tool_name="check_insurance_eligibility",
                arguments=ci_args.model_dump(mode="json"),
            )
            ci_res = await gateway.check_insurance_eligibility(ci_args)
            if isinstance(ci_res, ToolCallError):
                logger.log(
                    trace_id=trace_id,
                    actor_role=role,
                    user_request=user_request,
                    event_type="tool_error",
                    tool_name="check_insurance_eligibility",
                    result=ci_res.model_dump(mode="json"),
                )
                return FinalResult(trace_id=trace_id, status="error", error=ci_res)

            insurance = InsuranceEligibility.model_validate(ci_res)

            d = check_insurance_required(insurance)
            if not d.allowed:
                logger.log(
                    trace_id=trace_id,
                    actor_role=role,
                    user_request=user_request,
                    event_type="policy_block",
                    tool_name="check_insurance_eligibility",
                    result=insurance.model_dump(mode="json"),
                    decision=d.refusal.model_dump() if d.refusal else None,
                )
                return _refused(trace_id, d.refusal)  # type: ignore[arg-type]

        # 3) find slots
        d = check_role_allowed(role, "find_available_slots")
        if not d.allowed:
            logger.log(
                trace_id=trace_id,
                actor_role=role,
                user_request=user_request,
                event_type="policy_block",
                tool_name="find_available_slots",
                decision=d.refusal.model_dump() if d.refusal else None,
            )
            return _refused(trace_id, d.refusal)  # type: ignore[arg-type]

        fs_args = FindSlotsArgs(
            specialty=plan.specialty,
            date_range=plan.date_range,
            dry_run=(execution_mode == "dry-run"),
        )
        logger.log(
            trace_id=trace_id,
            actor_role=role,
            user_request=user_request,
            event_type="tool_call",
            tool_name="find_available_slots",
            arguments=fs_args.model_dump(mode="json"),
        )
        fs_res = await gateway.find_available_slots(fs_args)
        if isinstance(fs_res, ToolCallError):
            logger.log(
                trace_id=trace_id,
                actor_role=role,
                user_request=user_request,
                event_type="tool_error",
                tool_name="find_available_slots",
                result=fs_res.model_dump(mode="json"),
            )
            return FinalResult(trace_id=trace_id, status="error", error=fs_res)

        fs_res = cast(SlotSearchResponse, fs_res)

        if not fs_res.slots:
            refusal = Refusal(
                reason="No available slots in requested date range",
                reason_code="NO_SLOTS",
                required_action="Try a different date range or specialty",
            )
            logger.log(
                trace_id=trace_id,
                actor_role=role,
                user_request=user_request,
                event_type="policy_block",
                tool_name="find_available_slots",
                result={"slot_count": 0},
                decision=refusal.model_dump(),
            )
            return _refused(trace_id, refusal)

        chosen_slot = fs_res.slots[0]

        # 4) book appointment
        if not plan.book:
            refusal = Refusal(
                reason="Booking not requested",
                reason_code="BOOKING_NOT_REQUESTED",
            )
            return _refused(trace_id, refusal)

        d = check_role_allowed(role, "book_appointment")
        if not d.allowed:
            logger.log(
                trace_id=trace_id,
                actor_role=role,
                user_request=user_request,
                event_type="policy_block",
                tool_name="book_appointment",
                decision=d.refusal.model_dump() if d.refusal else None,
            )
            return _refused(trace_id, d.refusal)  # type: ignore[arg-type]

        # Shadow mode: do not write, but simulate using the slot.
        if execution_mode == "shadow":
            shadow_args = BookAppointmentArgs(
                patient_id=patient.id,
                slot_id=chosen_slot.slotId,
                idempotency_key=f"{trace_id}-{patient.id}-{chosen_slot.slotId}",
                dry_run=True,
            )
            appt = await gateway.book_appointment(shadow_args)
            if isinstance(appt, ToolCallError):
                logger.log(
                    trace_id=trace_id,
                    actor_role=role,
                    user_request=user_request,
                    event_type="tool_error",
                    tool_name="book_appointment",
                    result=appt.model_dump(mode="json"),
                )
                return FinalResult(trace_id=trace_id, status="error", error=appt)
            appt = cast(Appointment, appt)

            logger.log(
                trace_id=trace_id,
                actor_role=role,
                user_request=user_request,
                event_type="shadow_simulation",
                tool_name="book_appointment",
                arguments={"patient_id": patient.id, "slot_id": chosen_slot.slotId},
                result=appt.model_dump(mode="json"),
            )
            return FinalResult(
                trace_id=trace_id,
                status="ok",
                appointment=appt,
                insurance=insurance,
            )

        # Dry-run mode: do not call the booking tool at all.
        # We simulate an appointment using the chosen slot so values look realistic.
        if execution_mode == "dry-run":
            appt_res = Appointment(
                appointmentId=f"APT-DRYRUN-{chosen_slot.slotId}",
                patientId=patient.id,
                specialty=chosen_slot.specialty,
                time=chosen_slot.startTime,
            )
            logger.log(
                trace_id=trace_id,
                actor_role=role,
                user_request=user_request,
                event_type="dry_run_simulation",
                tool_name="book_appointment",
                arguments={"patient_id": patient.id, "slot_id": chosen_slot.slotId},
                result=appt_res.model_dump(mode="json"),
            )
            logger.log(
                trace_id=trace_id,
                actor_role=role,
                user_request=user_request,
                event_type="workflow_complete",
                result={
                    "appointment": appt_res.model_dump(mode="json"),
                    "insurance": insurance.model_dump(mode="json") if insurance else None,
                },
            )
            return FinalResult(
                trace_id=trace_id,
                status="ok",
                appointment=appt_res,
                insurance=insurance,
            )

        ba_args = BookAppointmentArgs(
            patient_id=patient.id,
            slot_id=chosen_slot.slotId,
            idempotency_key=f"{trace_id}-{patient.id}-{chosen_slot.slotId}",
            dry_run=False,
        )
        logger.log(
            trace_id=trace_id,
            actor_role=role,
            user_request=user_request,
            event_type="tool_call",
            tool_name="book_appointment",
            arguments=ba_args.model_dump(mode="json"),
        )

        appt_res = await gateway.book_appointment(ba_args)
        if isinstance(appt_res, ToolCallError):
            logger.log(
                trace_id=trace_id,
                actor_role=role,
                user_request=user_request,
                event_type="tool_error",
                tool_name="book_appointment",
                result=appt_res.model_dump(mode="json"),
            )
            return FinalResult(trace_id=trace_id, status="error", error=appt_res)

        appt_res = cast(Appointment, appt_res)

        logger.log(
            trace_id=trace_id,
            actor_role=role,
            user_request=user_request,
            event_type="workflow_complete",
            result={
                "appointment": appt_res.model_dump(mode="json"),
                "insurance": insurance.model_dump(mode="json") if insurance else None,
            },
        )

        return FinalResult(
            trace_id=trace_id,
            status="ok",
            appointment=appt_res,
            insurance=insurance,
        )


def build_plan_from_text(user_request: str, today: date) -> Plan | Refusal:
    lowered = user_request.lower()

    # Safety: refuse medical advice/diagnosis requests.
    if any(
        phrase in lowered
        for phrase in [
            "diagnose",
            "diagnosis",
            "treat",
            "treatment",
            "medication",
            "prescribe",
            "symptom",
            "what should i do",
        ]
    ):
        return Refusal(
            reason="Medical advice and diagnosis are not supported",
            reason_code="MEDICAL_ADVICE_DISALLOWED",
            required_action="Submit an operational request (scheduling/eligibility only)",
        )

    # Minimal deterministic extraction to avoid hallucinating.
    # We only support: "for patient GIVEN FAMILY" and a known specialty keyword.

    specialty_map = {
        "cardiology": "Cardiology",
        "neurology": "Neurology",
        "dermatology": "Dermatology",
    }

    specialty = None
    for k, v in specialty_map.items():
        if k in lowered:
            specialty = v
            break

    if specialty is None:
        return Refusal(
            reason="Missing or unsupported specialty",
            reason_code="MISSING_SPECIALTY",
            required_action="Specify a supported specialty (e.g., cardiology)",
        )

    # Very constrained name parse: "patient Ravi Kumar".
    parts = lowered.split("patient", 1)
    if len(parts) < 2:
        return Refusal(
            reason="Missing patient name",
            reason_code="MISSING_PATIENT_NAME",
            required_action="Provide patient given and family name",
        )

    tail = parts[1].strip()
    tokens = [t for t in tail.replace(",", " ").split() if t.isalpha()]
    if len(tokens) < 2:
        return Refusal(
            reason="Insufficient patient name",
            reason_code="MISSING_PATIENT_NAME",
            required_action="Provide patient given and family name",
        )

    given_name = tokens[0].capitalize()
    family_name = tokens[1].capitalize()

    dr = interpret_date_range(user_request, today)
    if dr is None:
        return Refusal(
            reason="Missing or unsupported time window",
            reason_code="MISSING_DATE_RANGE",
            required_action="Specify a date window like 'next week'",
        )

    wants_insurance = "insurance" in lowered or "eligibility" in lowered
    wants_booking = any(w in lowered for w in ["schedule", "book", "appointment", "follow-up", "follow up"])

    return Plan(
        given_name=given_name,
        family_name=family_name,
        specialty=specialty,
        date_range={"start": dr.start.isoformat(), "end": dr.end.isoformat()},
        check_insurance=wants_insurance,
        book=wants_booking,
    )


def load_settings() -> dict[str, str]:
    return {
        "HF_API_TOKEN": os.getenv("HF_API_TOKEN", ""),
        "HF_MODEL_ID": os.getenv("HF_MODEL_ID", ""),
        "BACKEND_BASE_URL": os.getenv("BACKEND_BASE_URL", "http://127.0.0.1:8001"),
        "AUDIT_LOG_PATH": os.getenv("AUDIT_LOG_PATH", "./audit/audit_log.jsonl"),
        "EXECUTION_MODE": os.getenv("EXECUTION_MODE", "dry-run"),
        "USER_ROLE": os.getenv("USER_ROLE", "clinician"),
    }
