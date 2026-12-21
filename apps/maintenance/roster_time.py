"""Keep wall-clock evidence distinct from instants used for interval arithmetic."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .roster_input import InputRow, Issue, PreparedRoster, RosterHeader


@dataclass(frozen=True)
class Span:
    start: datetime
    end: datetime


@dataclass(frozen=True)
class TimedRow:
    row: InputRow
    start: datetime | None
    end: datetime | None
    state: str
    day: date | None
    basis: str | None
    issues: tuple[Issue, ...]


@dataclass(frozen=True)
class TimedRoster:
    data: PreparedRoster
    bounds: Span | None
    rows: tuple[TimedRow, ...]
    issues: tuple[Issue, ...]


@dataclass(frozen=True)
class Due:
    original_iso: str | None
    original_zone: str | None
    instant: datetime | None
    local: datetime | None
    day_delta: int | None
    blockers: tuple[str, ...]


def locate_due(header: RosterHeader, due: datetime | None) -> Due:
    reasons = [] if header.valid else ["invalid_header"]
    original = due.isoformat() if due is not None else None
    zone = getattr(due.tzinfo, "key", None) if due is not None else None
    instant = local = delta = None
    if due is None or due.utcoffset() is None:
        reasons.append("missing_due")
    elif header.zone:
        try:
            instant = due.astimezone(UTC)
            local = instant.astimezone(ZoneInfo(header.zone))
            delta = (local.date() - due.date()).days
            if header.range_valid and not header.start <= local.date() <= header.end:
                reasons.append("outside")
        except (OverflowError, ValueError):
            reasons.append("conversion_failed")
    return Due(original, zone, instant, local, delta, tuple(reasons))


def _roundtrip(stamp, zone):
    try:
        instant = stamp.astimezone(UTC)
        local = instant.astimezone(zone)
        if local.replace(tzinfo=None) == stamp.replace(tzinfo=None) and local.utcoffset() == stamp.utcoffset():
            return instant
    except (OverflowError, ValueError):
        return None


def _midnight(day, zone):
    wall = datetime.combine(day, time.min, tzinfo=zone)
    candidates = {_roundtrip(wall.replace(fold=f), zone) for f in (0, 1)} - {None}
    if len(candidates) == 1:
        return candidates.pop()


def _bounds(header, zone, issues):
    if not header.range_valid or not zone:
        return None
    start = _midnight(header.start, zone)
    if not start:
        issues.append(Issue(None, "start", "boundary", f"{header.start} 午夜无法唯一确定", "请核对起日和时区"))
    if header.end == date.max:
        issues.append(Issue(None, "end", "overflow", f"{header.end} 的次日超出范围", "请核对止日"))
        return None
    after = header.end + timedelta(days=1)
    end = _midnight(after, zone)
    if not end:
        issues.append(Issue(None, "end", "boundary", f"{after} 午夜无法唯一确定", "请核对止日和时区"))
    if start and end:
        return Span(start, end)


def _endpoint(row, field, zone, issues):
    value = getattr(row, field)
    if value is None:
        return None
    if value.utcoffset() is None:
        issues.append(Issue(row.position, field, "naive", "时刻没有偏移", "请填写当地日期时间及实际偏移"))
    elif zone:
        instant = _roundtrip(value, zone)
        if instant is not None:
            return instant
        issues.append(Issue(row.position, field, "invalid_time", "当地钟点或偏移无法往返换算", "请核对时区、日期和偏移"))


def _attribution(row, issues):
    first, last = row.start.date(), row.end.date()
    invalid = {i.field for i in issues}
    if row.day and not first <= row.day <= last:
        issues.append(Issue(row.position, "day", "day_outside", "归属日不在班次起止日期之间", "请澄清本班归属日期"))
        invalid.add("day")
    if first == last:
        return (None, None) if "day" in invalid else (first, "起止同日")
    label = f"{row.ref} 班" if row.ref else "本班"
    for field, value, name in (("day", row.day, "日期"), ("evidence", row.evidence, "依据")):
        if not value and field not in invalid:
            issues.append(Issue(row.position, field, "missing_" + field, f"缺少跨夜归属{name}",
                                f"请补 {label}本次跨夜归属{name}"))
    if row.day and row.evidence and "day" not in invalid:
        return row.day, row.evidence
    return None, None


def _timed(row, zone, bounds):
    issues = list(row.issues)
    start = _endpoint(row, "start", zone, issues)
    end = _endpoint(row, "end", zone, issues)
    state = "invalid"
    day = basis = None
    if start and end:
        if start >= end:
            code = "zero" if start == end else "reversed"
            reason = "班次时长为零" if start == end else "结束早于开始"
            issues.append(Issue(row.position, "end", code, reason, "请明写两端实际日期和时刻"))
        elif not bounds:
            state = "unknown"
        elif bounds.start <= start and end <= bounds.end:
            state = "inside"
        else:
            state = "outside"
            issues.append(Issue(row.position, "interval", "outside", "班次跨出声明范围", "请扩大覆盖期，不能裁剪班次"))
        if start < end:
            day, basis = _attribution(row, issues)
    return TimedRow(row, start, end, state, day, basis, tuple(issues))


def resolve_times(data: PreparedRoster) -> TimedRoster:
    zone = ZoneInfo(data.header.zone) if data.header.zone else None
    issues = [i for i in data.issues if i.position is None]
    bounds = _bounds(data.header, zone, issues)
    rows = tuple(_timed(row, zone, bounds) for row in data.rows)
    issues.extend(i for x in rows for i in x.issues)
    return TimedRoster(data, bounds, rows, tuple(issues))
