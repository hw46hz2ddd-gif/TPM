"""Freeze the supplied calendar without interpreting any source text."""

from dataclasses import dataclass, fields
from datetime import date
from functools import cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones


@dataclass(frozen=True)
class DayRow:
    day: date | None
    work: bool | None
    adjusted: bool | None
    evidence: str | None = None
    sheet: str | None = None
    number: int | None = None


@dataclass(frozen=True)
class Candidate:
    ref: str
    version: str
    source: str
    zone: str
    start: date
    end: date
    rows: list[DayRow] | tuple[DayRow, ...]


@dataclass(frozen=True)
class HeaderValues:
    ref: str | None
    version: str | None
    source: str | None
    zone: str | None
    start: date | None
    end: date | None


@dataclass(frozen=True)
class Header(HeaderValues):
    raw: HeaderValues
    valid: bool
    range_valid: bool


@dataclass(frozen=True)
class Issue:
    position: int | None
    field: str
    code: str
    reason: str
    advice: str


@dataclass(frozen=True, kw_only=True)
class Row(DayRow):
    position: int
    raw: DayRow | None
    issues: tuple[Issue, ...]


@dataclass(frozen=True)
class Prepared:
    header: Header
    rows: tuple[Row, ...]
    issues: tuple[Issue, ...]


def _text(value):
    if type(value) is str and "\x00" not in value:
        return value.strip() or None


def _date(value):
    return value if type(value) is date else None


def _safe(value):
    return value if type(value) in (str, date, bool, int) else None


@cache
def _named_zones():
    # Some hosts also load system files such as posixrules. Factory denotes unspecified local time.
    return available_timezones().difference({"Factory", "localtime", "posixrules"})


def _header(candidate, issues):
    raw = HeaderValues(*(_safe(getattr(candidate, f.name)) for f in fields(HeaderValues)))
    ref, version, source, zone = map(_text, (raw.ref, raw.version, raw.source, raw.zone))
    for field, value, label in (("ref", ref, "日历引用"), ("version", version, "版本"), ("source", source, "来源")):
        if value is None:
            issues.append(Issue(None, field, "invalid_text", f"{label}缺失或无效", f"请填写{label}文本"))
    try:
        if not zone or zone not in _named_zones():
            raise ValueError
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        zone = None
        issues.append(Issue(None, "zone", "invalid_zone", "无法确定当地时间", "请提供有效的 IANA 时区名"))
    start, end = _date(raw.start), _date(raw.end)
    for field, value in (("start", start), ("end", end)):
        if value is None:
            issues.append(Issue(None, field, "invalid_date", "覆盖期边界无效", "请填写自然日"))
    if start and end and start > end:
        issues.append(Issue(None, "end", "reversed", "结束日早于起始日", "请核对覆盖期"))
    return Header(ref, version, source, zone, start, end, raw, not issues, bool(start and end and start <= end))


def _row(position, row):
    if type(row) is not DayRow:
        issue = Issue(position, "row", "invalid_row", "逐日记录格式无效", "请提供日期和安排")
        return Row(None, None, None, position=position, raw=None, issues=(issue,))

    raw = DayRow(*(_safe(getattr(row, f.name)) for f in fields(DayRow)))
    issues = []

    def invalid(field, advice):
        issues.append(Issue(position, field, "invalid_field", "资料缺失或无效", advice))

    day = _date(row.day)
    if not day:
        invalid("day", "请填写自然日")
    work = row.work if type(row.work) is bool else None
    adjusted = row.adjusted if type(row.adjusted) is bool else None
    if work is None:
        invalid("work", "请明确工作或休息")
    if adjusted is None:
        invalid("adjusted", "请明确是否调休")
    evidence, sheet = _text(row.evidence), _text(row.sheet)
    if not evidence and (adjusted or row.evidence is not None):
        invalid("evidence", "调休请补充依据，普通日可省略附注")
    if not sheet and row.sheet is not None:
        invalid("sheet", "请核对原表名")
    number = row.number
    if number is not None and (type(number) is not int or number <= 0):
        invalid("number", "请填写正整数原行号")
        number = None
    return Row(day, work, adjusted, evidence, sheet, number, position=position, raw=raw, issues=tuple(issues))


def prepare(candidate: Candidate) -> Prepared:
    if type(candidate) is not Candidate or type(candidate.rows) not in (list, tuple):
        raise TypeError("请提供一版候选日历和有序逐日清单")
    issues = []
    header = _header(candidate, issues)
    rows = tuple(_row(i, r) for i, r in enumerate(tuple(candidate.rows), 1))
    issues.extend(issue for row in rows for issue in row.issues)
    return Prepared(header, rows, tuple(issues))
