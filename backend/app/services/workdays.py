"""Рабочие дни для откладывания рассмотрения (ФТ-08, Т-09).

Рабочие дни — понедельник–пятница; праздничные дни пока не учитываются (производственный
календарь подключается заменой функции is_workday).
"""

from __future__ import annotations

from datetime import datetime, timedelta


def is_workday(day: datetime) -> bool:
    return day.weekday() < 5


def add_workdays(start: datetime, days: int) -> datetime:
    """Тот же час через `days` рабочих дней: пятница + 1 → понедельник."""
    result = start
    added = 0
    while added < days:
        result += timedelta(days=1)
        if is_workday(result):
            added += 1
    return result
