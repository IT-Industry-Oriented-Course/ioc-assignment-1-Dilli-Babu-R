from __future__ import annotations

import asyncio
import json
from datetime import date

import typer
from dotenv import load_dotenv

from agent.llm import HuggingFaceJsonLlm, LlmConfig
from agent.orchestrator import build_plan_from_text, load_settings, run_workflow
from agent.planner import plan_with_llm
from agent.schemas import FinalResult, Refusal
from agent.tool_manifest import tool_manifest

app = typer.Typer(add_completion=False)


@app.command()
def tools() -> None:
    """Print tool JSON schemas for function calling."""

    typer.echo(json.dumps(tool_manifest(), indent=2))


@app.command()
def run(
    request: str | None = typer.Argument(None, help="Natural language request"),
    demo: bool = typer.Option(False, help="Run demo scenarios"),
) -> None:
    load_dotenv()
    settings = load_settings()

    if demo:
        scenarios = [
            "Schedule a cardiology follow-up for patient Ravi Kumar next week and check insurance eligibility",
            "Schedule a neurology follow-up for patient Asha Patel tomorrow and check insurance eligibility",
            "Schedule a cardiology follow-up next week",  # refusal
        ]
        for s in scenarios:
            typer.echo(_run_once(s, settings))
        return

    if request is None:
        request = input("Request> ").strip()

    typer.echo(_run_once(request, settings))


def _run_once(request: str, settings: dict[str, str]) -> str:
    # Prefer LLM planning if configured; otherwise deterministic parsing.
    hf_token = settings.get("HF_API_TOKEN") or ""
    hf_model = settings.get("HF_MODEL_ID") or ""

    plan = None
    if hf_token and hf_model:
        try:
            llm = HuggingFaceJsonLlm(LlmConfig(api_token=hf_token, model_id=hf_model))
            planner_out, interpreted = asyncio.run(plan_with_llm(llm, request, today=date.today()))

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
                return FinalResult(trace_id="TRACE-N/A", status="refused", refusal=refusal).model_dump_json()

            if interpreted is None:
                refusal = Refusal(
                    reason="Missing or unsupported time window",
                    reason_code="MISSING_DATE_RANGE",
                    required_action="Specify a date window like 'next week'",
                )
                return FinalResult(trace_id="TRACE-N/A", status="refused", refusal=refusal).model_dump_json()

            plan = build_plan_from_text(
                f"Schedule {planner_out.specialty} for patient {planner_out.given_name} {planner_out.family_name} {planner_out.time_phrase or ''}",
                today=date.today(),
            )
            if isinstance(plan, Refusal):
                return FinalResult(trace_id="TRACE-N/A", status="refused", refusal=plan).model_dump_json()

            plan.check_insurance = planner_out.check_insurance
            plan.book = planner_out.book
            plan.date_range = {"start": interpreted.start.isoformat(), "end": interpreted.end.isoformat()}
        except Exception:
            # If HF is unavailable / model is not exposed, fall back to deterministic parsing.
            plan = None

    if plan is None:
        plan = build_plan_from_text(request, today=date.today())
        if isinstance(plan, Refusal):
            out = FinalResult(trace_id="TRACE-N/A", status="refused", refusal=plan)
            return out.model_dump_json()

    exec_mode = settings.get("EXECUTION_MODE", "dry-run")
    if exec_mode not in {"dry-run", "commit", "shadow"}:
        exec_mode = "dry-run"

    result = asyncio.run(
        run_workflow(
            user_request=request,
            role=settings["USER_ROLE"],
            execution_mode=exec_mode,  # type: ignore[arg-type]
            backend_base_url=settings["BACKEND_BASE_URL"],
            audit_log_path=settings["AUDIT_LOG_PATH"],
            plan=plan,
        )
    )
    return result.model_dump_json()


if __name__ == "__main__":
    app()
