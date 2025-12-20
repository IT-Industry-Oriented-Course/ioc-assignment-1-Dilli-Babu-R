from __future__ import annotations

from utils.phi_redaction import redact_phi


def test_redaction_rules() -> None:
    obj = {
        "name": {"given": "Ravi", "family": "Kumar"},
        "birthDate": "1987-05-14",
        "insuranceId": "INS-9001",
        "patientId": "PAT-1021",
        "other": {"x": 1},
    }
    red = redact_phi(obj)
    assert red["name"] == "REDACTED"
    assert red["birthDate"] == "REDACTED"
    assert red["insuranceId"].startswith("HASH:")
    assert red["patientId"].startswith("HASH:")
    assert red["other"]["x"] == 1
