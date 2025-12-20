from __future__ import annotations

import os
from typing import Any

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

from agent.tools import (
    BookAppointmentArgs,
    CheckInsuranceArgs,
    FindSlotsArgs,
    SearchPatientArgs,
    ToolCallError,
)


def _serialize(result: Any) -> Any:
    if hasattr(result, "model_dump"):
        return result.model_dump(mode="json")
    return result


load_dotenv()
BACKEND_BASE_URL = os.getenv("BACKEND_BASE_URL", "http://127.0.0.1:8001")

mcp = FastMCP("clinical-tools")


def _backend_client():
    # Import here so we never shadow the third-party `mcp` package.
    from agent.tools import BackendClient

    return BackendClient(BACKEND_BASE_URL)


@mcp.tool()
async def search_patient(given_name: str, family_name: str, dry_run: bool = False) -> dict:
    """Search patient using FHIR-style query."""

    client = _backend_client()
    res = await client.search_patient(SearchPatientArgs(given_name=given_name, family_name=family_name, dry_run=dry_run))
    if isinstance(res, ToolCallError):
        return {"error": _serialize(res)}
    return _serialize(res)


@mcp.tool()
async def check_insurance_eligibility(insurance_id: str, dry_run: bool = False) -> dict:
    """Check insurance eligibility."""

    client = _backend_client()
    res = await client.check_insurance_eligibility(CheckInsuranceArgs(insurance_id=insurance_id, dry_run=dry_run))
    if isinstance(res, ToolCallError):
        return {"error": _serialize(res)}
    return _serialize(res)


@mcp.tool()
async def find_available_slots(
    specialty: str,
    date_range: dict[str, str],
    dry_run: bool = False,
) -> dict:
    """Find appointment slots."""

    client = _backend_client()
    res = await client.find_available_slots(FindSlotsArgs(specialty=specialty, date_range=date_range, dry_run=dry_run))
    if isinstance(res, ToolCallError):
        return {"error": _serialize(res)}
    return _serialize(res)


@mcp.tool()
async def book_appointment(
    patient_id: str,
    slot_id: str,
    idempotency_key: str | None = None,
    dry_run: bool = False,
) -> dict:
    """Book appointment."""

    client = _backend_client()
    res = await client.book_appointment(
        BookAppointmentArgs(
            patient_id=patient_id,
            slot_id=slot_id,
            idempotency_key=idempotency_key,
            dry_run=dry_run,
        )
    )
    if isinstance(res, ToolCallError):
        return {"error": _serialize(res)}
    return _serialize(res)


if __name__ == "__main__":
    # Default transport is stdio.
    mcp.run()
