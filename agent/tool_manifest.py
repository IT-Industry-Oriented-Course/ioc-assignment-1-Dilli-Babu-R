from __future__ import annotations

from typing import Any

from agent.tools import TOOL_SPECS


def tool_manifest() -> list[dict[str, Any]]:
    """Returns tool definitions with JSON Schemas suitable for function-calling prompts."""

    out: list[dict[str, Any]] = []
    for spec in TOOL_SPECS.values():
        out.append(
            {
                "name": spec.name,
                "description": spec.description,
                "parameters": spec.json_schema,
            }
        )
    return out
