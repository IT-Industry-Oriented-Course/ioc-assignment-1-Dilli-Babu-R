from __future__ import annotations

from datetime import date

from agent.temporal import interpret_date_range


def test_next_week_range() -> None:
    today = date(2025, 12, 19)  # Friday
    dr = interpret_date_range("next week", today)
    assert dr is not None
    assert dr.start.isoformat() == "2025-12-22"  # Monday
    assert dr.end.isoformat() == "2025-12-28"    # Sunday
