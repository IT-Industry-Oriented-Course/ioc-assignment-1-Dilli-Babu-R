from __future__ import annotations

import json
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from agent.llm import HuggingFaceJsonLlm
from agent.temporal import interpret_date_range


class PlannerConfidence(BaseModel):
    patient_name: float = Field(ge=0.0, le=1.0)
    specialty: float = Field(ge=0.0, le=1.0)
    date_range: float = Field(ge=0.0, le=1.0)


class PlannerOutput(BaseModel):
    given_name: str | None = None
    family_name: str | None = None
    specialty: Literal["Cardiology", "Neurology", "Dermatology"] | None = None
    time_phrase: str | None = None
    check_insurance: bool = True
    book: bool = True
    confidence: PlannerConfidence


SYSTEM_RULES = """
You are a clinical workflow orchestration planner.

Hard rules:
- Do NOT provide diagnosis or medical advice.
- Do NOT invent patient identifiers (patient_id, insurance_id, slot_id).
- Only extract: patient given name, patient family name, specialty, and a time phrase.
- If a field is missing or ambiguous, set it to null and lower confidence.
- Output MUST be valid JSON matching the schema exactly.
- Output MUST contain a confidence object with values 0..1.
""".strip()


def _planner_schema() -> dict:
    return PlannerOutput.model_json_schema()


def build_planner_prompt(user_request: str) -> str:
    schema = json.dumps(_planner_schema(), ensure_ascii=False)
    return (
        f"{SYSTEM_RULES}\n\n"
        f"JSON schema:\n{schema}\n\n"
        f"User request:\n{user_request}\n\n"
        f"Return ONLY the JSON object." 
    )


async def plan_with_llm(llm: HuggingFaceJsonLlm, user_request: str, today: date):
    data = await llm.complete_json(build_planner_prompt(user_request))
    parsed = PlannerOutput.model_validate(data)

    # Convert time phrase into a strict date range deterministically.
    if parsed.time_phrase is None:
        interpreted = interpret_date_range(user_request, today)
    else:
        interpreted = interpret_date_range(parsed.time_phrase, today) or interpret_date_range(user_request, today)

    return parsed, interpreted
