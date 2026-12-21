"""Local dates for one candidate. The original due instant never changes."""

from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from .calendar_coverage import Coverage, Day


@dataclass(frozen=True)
class FirstDay:
    original: datetime | None
    local: datetime | None
    day: Day | None
    day_delta: int | None
    reason: str = ""


def locate(coverage: Coverage, first_due: datetime | None) -> FirstDay:
    header = coverage.data.header
    if not header.valid:
        return FirstDay(first_due, None, None, None, "请先补正候选日历表头")
    if first_due is None or first_due.utcoffset() is None:
        return FirstDay(first_due, None, None, None, "请补充带时区的首期时点")
    try:
        local = first_due.astimezone(ZoneInfo(header.zone))
    except (OverflowError, ValueError):
        return FirstDay(first_due, None, None, None, "无法可靠换算首期时点，请核对时区及日期范围")
    day = coverage.at(local.date())
    return FirstDay(first_due, local, day, (local.date() - first_due.date()).days)
