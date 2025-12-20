from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class InterpretedDateRange:
    start: date
    end: date
    confidence: float


_WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}


def interpret_date_range(text: str, today: date) -> InterpretedDateRange | None:
    t = text.lower()

    if "next week" in t:
        # Next week = next Monday..Sunday relative to today
        days_until_monday = (7 - today.weekday()) % 7
        if days_until_monday == 0:
            days_until_monday = 7
        start = today + timedelta(days=days_until_monday)
        end = start + timedelta(days=6)
        return InterpretedDateRange(start=start, end=end, confidence=0.9)

    if "tomorrow" in t:
        d = today + timedelta(days=1)
        return InterpretedDateRange(start=d, end=d, confidence=0.95)

    m = re.search(r"next\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)", t)
    if m:
        target = _WEEKDAYS[m.group(1)]
        delta = (target - today.weekday()) % 7
        if delta == 0:
            delta = 7
        d = today + timedelta(days=delta)
        return InterpretedDateRange(start=d, end=d, confidence=0.85)

    return None
