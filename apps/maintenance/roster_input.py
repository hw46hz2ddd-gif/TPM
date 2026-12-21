"""Snapshot one supplied roster without interpreting the source text."""

from dataclasses import dataclass, fields
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .calendar_input import Issue, _named_zones


@dataclass(frozen=True)
class ShiftRow:
    ref: str
    start: datetime
    end: datetime
    day: date | None = None
    evidence: str | None = None
    sheet: str | None = None
    number: int | None = None


@dataclass(frozen=True)
class Roster:
    ref: str
    version: str
    source: str
    zone: str
    start: date
    end: date
    rows: list[ShiftRow] | tuple[ShiftRow, ...]


@dataclass(frozen=True)
class HeaderValues:
    ref: str | None
    version: str | None
    source: str | None
    zone: str | None
    start: date | None
    end: date | None


@dataclass(frozen=True)
class RosterHeader(HeaderValues):
    raw: HeaderValues
    valid: bool
    range_valid: bool


@dataclass(frozen=True)
class InputRow:
    position: int
    raw: ShiftRow | None
    ref: str | None
    start: datetime | None
    end: datetime | None
    day: date | None
    evidence: str | None
    sheet: str | None
    number: int | None
    issues: tuple[Issue, ...]


@dataclass(frozen=True)
class PreparedRoster:
    header: RosterHeader
    rows: tuple[InputRow, ...]
    issues: tuple[Issue, ...]


def _safe(value):
    if type(value) in (str, date, bool, int, float):
        return value
    if type(value) is datetime:
        if value.tzinfo is None or type(value.tzinfo) is timezone:
            return value
        # A file-backed ZoneInfo cannot be deep-copied. Freeze each endpoint
        # at its own offset so folds and the supplied zone name survive.
        try:
            offset = value.utcoffset()
        except Exception:
            # A caller-defined tzinfo can raise arbitrary errors on this endpoint.
            return None
        if offset is not None:
            if type(value.tzinfo) is ZoneInfo:
                name = value.tzinfo.key or value.tzname()
                if type(name) is str:
                    return value.replace(tzinfo=timezone(offset, name))
            return value.replace(tzinfo=timezone(offset))


def _text(value):
    if type(value) is str and "\x00" not in value:
        return value.strip() or None


def _header(roster):
    raw = HeaderValues(*(_safe(getattr(roster, f.name)) for f in fields(HeaderValues)))
    issues = []
    ref, version, source, zone = map(_text, (raw.ref, raw.version, raw.source, raw.zone))
    for key, value, name in (("ref", ref, "班表标识"), ("version", version, "版本"), ("source", source, "来源")):
        if value is None:
            issues.append(Issue(None, key, "invalid_text", f"{name}缺失或无效", f"请填写{name}文本"))
    try:
        if zone not in _named_zones():
            raise ValueError
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        zone = None
        issues.append(Issue(None, "zone", "invalid_zone", "无法确定班表时区", "请提供有效的 IANA 时区名"))
    start = raw.start if type(raw.start) is date else None
    end = raw.end if type(raw.end) is date else None
    for key, value in (("start", start), ("end", end)):
        if value is None:
            issues.append(Issue(None, key, "invalid_date", "覆盖边界无效", "请填写本地自然日"))
    if start and end and start > end:
        issues.append(Issue(None, "end", "reversed", "结束日早于起始日", "请核对起止日期"))
    valid_range = bool(start and end and start <= end)
    return RosterHeader(ref, version, source, zone, start, end, raw, not issues, valid_range), issues


def _row(position, row):
    if type(row) is not ShiftRow:
        issue = Issue(position, "row", "invalid_row", "班次记录格式无效", "请提供一条逐班记录")
        return InputRow(position, None, None, None, None, None, None, None, None, (issue,))

    raw = ShiftRow(*(_safe(getattr(row, f.name)) for f in fields(ShiftRow)))
    issues = []

    def invalid(key, advice):
        issues.append(Issue(position, key, "invalid_field", "资料缺失或无效", advice))

    ref, evidence, sheet = map(_text, (raw.ref, raw.evidence, raw.sheet))
    if not ref:
        invalid("ref", "请填写班次引用")
    if not evidence and row.evidence is not None:
        invalid("evidence", "请核对归属依据")
    if not sheet and row.sheet is not None:
        invalid("sheet", "请核对原表名")
    number = raw.number
    if row.number is not None and (type(number) is not int or number <= 0):
        invalid("number", "请填写正整数原行号")
        number = None
    day = raw.day if type(raw.day) is date else None
    if day is None and row.day is not None:
        invalid("day", "请填写归属自然日")
    start = raw.start if type(raw.start) is datetime else None
    end = raw.end if type(raw.end) is datetime else None
    for key, stamp in (("start", start), ("end", end)):
        if stamp is None:
            invalid(key, "请填写带偏移的日期时间")
    return InputRow(position, raw, ref, start, end, day, evidence, sheet, number, tuple(issues))


def prepare_roster(roster: Roster) -> PreparedRoster:
    if type(roster) is not Roster or type(roster.rows) not in (list, tuple):
        raise TypeError("请提供一版候选班表和有序逐班清单")
    supplied = tuple(roster.rows)
    header, issues = _header(roster)
    rows = tuple(_row(i, row) for i, row in enumerate(supplied, 1))
    issues.extend(issue for row in rows for issue in row.issues)
    return PreparedRoster(header, rows, tuple(issues))
