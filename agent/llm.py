from __future__ import annotations

import json
from dataclasses import dataclass

import httpx


@dataclass(frozen=True)
class LlmConfig:
    api_token: str
    model_id: str
    timeout_s: float = 20.0


class HuggingFaceJsonLlm:
    """Very small HF Inference client that enforces JSON-only outputs.

    This is NOT a medical QA model usage; it is constrained to produce tool plans.
    """

    def __init__(self, config: LlmConfig):
        self._cfg = config

    async def complete_json(self, prompt: str) -> dict:
        url = f"https://api-inference.huggingface.co/models/{self._cfg.model_id}"
        headers = {"Authorization": f"Bearer {self._cfg.api_token}"}
        payload = {
            "inputs": prompt,
            "parameters": {
                "temperature": 0.0,
                "return_full_text": False,
                "max_new_tokens": 500,
            },
        }

        async with httpx.AsyncClient(timeout=self._cfg.timeout_s) as client:
            r = await client.post(url, headers=headers, json=payload)

        r.raise_for_status()
        data = r.json()

        # HF may return list of generations or dict depending on model.
        if isinstance(data, list) and data and isinstance(data[0], dict) and "generated_text" in data[0]:
            text = data[0]["generated_text"]
        elif isinstance(data, dict) and "generated_text" in data:
            text = data["generated_text"]
        else:
            raise ValueError("Unexpected HF response shape")

        text = text.strip()
        # Best-effort: take the first JSON object in the output.
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError("LLM did not return JSON")
        return json.loads(text[start : end + 1])
