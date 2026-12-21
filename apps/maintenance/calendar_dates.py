"""Local dates for one candidate. The original due instant never changes."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .calendar_coverage import Coverage, Day


@dataclass(frozen=True)
class FirstDay:
    original: datetime | None
    local: datetime | None
    day: Day | None
    day_delta: int | None
    reason: str = ""
    original_iso: str | None = field(init=False)

    def __post_init__(self):
        # Same-zone datetime equality ignores fold. Include the original UTC offset in value identity.
        raw = self.original.isoformat() if self.original is not None else None
        object.__setattr__(self, "original_iso", raw)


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


@dataclass(frozen=True)
class WorkdayHint:
    target: Day | None
    rest: tuple[Day, ...]
    blocked: Day | None = None
    reason: str = ""


def next_workday(coverage: Coverage, first: FirstDay) -> WorkdayHint | None:
    day = first.day
    if day is None or day.work is not False:
        return None
    rest = []
    while day.work is False:
        rest.append(day)
        if day.day == coverage.data.header.end:
            return WorkdayHint(None, tuple(rest), reason="请补充后续覆盖")
        day = coverage.at(day.day + timedelta(days=1))
        if day.work is None:
            return WorkdayHint(None, tuple(rest), day, "无法确定下一工作日，请补正中间日期记录")
    return WorkdayHint(day, tuple(rest))
