from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from agent.llm import HuggingFaceJsonLlm, LlmConfig
from agent.orchestrator import build_plan_from_text, load_settings, run_workflow
from agent.planner import plan_with_llm
from agent.schemas import FinalResult, Refusal


class RunRequest(BaseModel):
    request: str = Field(min_length=1)
    role: str | None = None
    execution_mode: str | None = None
    use_mcp: bool | None = None
    planning_mode: str | None = None  # auto | deterministic | hf


class AuditTraceResponse(BaseModel):
    trace_id: str
    events: list[dict[str, Any]]


app = FastAPI(title="Clinical Agent Demo UI", version="0.1.0")

_UI_PATH = Path(__file__).parent / "ui" / "index.html"


@app.get("/")
async def index() -> FileResponse:
    if not _UI_PATH.exists():
        raise HTTPException(status_code=500, detail="UI missing")
    return FileResponse(_UI_PATH)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/run")
async def api_run(body: RunRequest) -> dict[str, Any]:
    load_dotenv()
    settings = load_settings()

    role = body.role or settings.get("USER_ROLE", "clinician")
    execution_mode = body.execution_mode or settings.get("EXECUTION_MODE", "dry-run")
    if execution_mode not in {"dry-run", "commit", "shadow"}:
        execution_mode = "dry-run"

    if body.use_mcp is None:
        use_mcp = os.getenv("USE_MCP", "0") in {"1", "true", "True"}
    else:
        use_mcp = body.use_mcp

    # Ensure per-request MCP selection (without mutating global settings elsewhere).
    if use_mcp:
        os.environ["USE_MCP"] = "1"
    else:
        os.environ.pop("USE_MCP", None)

    planning_mode = (body.planning_mode or "auto").strip().lower()
    if planning_mode not in {"auto", "deterministic", "hf"}:
        planning_mode = "auto"

    # Prefer LLM planning if configured; otherwise deterministic parsing.
    hf_token = settings.get("HF_API_TOKEN") or ""
    hf_model = settings.get("HF_MODEL_ID") or ""

    plan = None
    if planning_mode in {"auto", "hf"} and hf_token and hf_model:
        try:
            llm = HuggingFaceJsonLlm(LlmConfig(api_token=hf_token, model_id=hf_model))
            planner_out, interpreted = await plan_with_llm(llm, body.request, today=date.today())

            if (
                planner_out.given_name is None
                or planner_out.family_name is None
                or planner_out.specialty is None
            ):
                refusal = Refusal(
                    reason="Insufficient information to safely plan tool execution",
                    reason_code="INSUFFICIENT_INFORMATION",
                    required_action="Provide patient given+family name, specialty, and a time window",
                )
                out = FinalResult(trace_id="TRACE-N/A", status="refused", refusal=refusal)
                return json.loads(out.model_dump_json())

            if interpreted is None:
                refusal = Refusal(
                    reason="Missing or unsupported time window",
                    reason_code="MISSING_DATE_RANGE",
                    required_action="Specify a date window like 'next week'",
                )
                out = FinalResult(trace_id="TRACE-N/A", status="refused", refusal=refusal)
                return json.loads(out.model_dump_json())

            plan = build_plan_from_text(
                f"Schedule {planner_out.specialty} for patient {planner_out.given_name} {planner_out.family_name} {planner_out.time_phrase or ''}",
                today=date.today(),
            )
            if isinstance(plan, Refusal):
                out = FinalResult(trace_id="TRACE-N/A", status="refused", refusal=plan)
                return json.loads(out.model_dump_json())

            plan.check_insurance = planner_out.check_insurance
            plan.book = planner_out.book
            plan.date_range = {"start": interpreted.start.isoformat(), "end": interpreted.end.isoformat()}
        except Exception:
            # HF can fail (model gated/unavailable). In auto mode we fall back; in hf mode we refuse.
            if planning_mode == "hf":
                refusal = Refusal(
                    reason="HF planning failed or is unavailable",
                    reason_code="HF_PLANNING_FAILED",
                    required_action="Switch to deterministic planning or verify HF model/token",
                )
                out = FinalResult(trace_id="TRACE-N/A", status="refused", refusal=refusal)
                return json.loads(out.model_dump_json())
            plan = None

    if plan is None:
        if planning_mode == "hf" and not (hf_token and hf_model):
            refusal = Refusal(
                reason="HF planning not configured",
                reason_code="HF_NOT_CONFIGURED",
                required_action="Set HF_API_TOKEN and HF_MODEL_ID (or use deterministic planning)",
            )
            out = FinalResult(trace_id="TRACE-N/A", status="refused", refusal=refusal)
            return json.loads(out.model_dump_json())

        plan = build_plan_from_text(body.request, today=date.today())
        if isinstance(plan, Refusal):
            out = FinalResult(trace_id="TRACE-N/A", status="refused", refusal=plan)
            return json.loads(out.model_dump_json())

    result = await run_workflow(
        user_request=body.request,
        role=role,
        execution_mode=execution_mode,  # type: ignore[arg-type]
        backend_base_url=settings.get("BACKEND_BASE_URL", "http://127.0.0.1:8001"),
        audit_log_path=settings.get("AUDIT_LOG_PATH", "./audit/audit_log.jsonl"),
        plan=plan,
    )

    return json.loads(result.model_dump_json())


@app.get("/api/audit/{trace_id}")
async def api_audit(trace_id: str) -> AuditTraceResponse:
    load_dotenv()
    settings = load_settings()
    audit_path = Path(settings.get("AUDIT_LOG_PATH", "./audit/audit_log.jsonl"))
    if not audit_path.exists():
        return AuditTraceResponse(trace_id=trace_id, events=[])

    events: list[dict[str, Any]] = []
    try:
        with audit_path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if isinstance(obj, dict) and obj.get("trace_id") == trace_id:
                    events.append(obj)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read audit log: {type(e).__name__}")

    return AuditTraceResponse(trace_id=trace_id, events=events)
