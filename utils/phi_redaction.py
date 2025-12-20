from __future__ import annotations

import hashlib
from datetime import date, datetime
from typing import Any


PHI_REDACT_FIELDS = {"given", "family", "name", "birthDate", "dateOfBirth", "dob"}
HASH_FIELDS = {"insuranceId", "insurance_id", "patientId", "patient_id"}


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def redact_phi(value: Any) -> Any:
    """Redact PHI in a JSON-serializable structure.

    Rules:
    - Names and DOB are redacted.
    - Patient/insurance identifiers are hashed.

    This is intentionally conservative and should be applied before persistence.
    """

    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if k in PHI_REDACT_FIELDS:
                out[k] = "REDACTED"
                continue
            if k in HASH_FIELDS and isinstance(v, str):
                out[k] = f"HASH:{_hash(v)}"
                continue
            out[k] = redact_phi(v)
        return out

    if isinstance(value, list):
        return [redact_phi(v) for v in value]

    if isinstance(value, (date, datetime)):
        # Dates are PHI in this project; redact fully.
        return "REDACTED"

    return value
