"""Group supplied rows by local date, keeping every source position."""

from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from operator import attrgetter

from .calendar_input import Prepared


@dataclass(frozen=True)
class Day:
    day: date
    state: str
    positions: tuple[int, ...] = ()
    work: bool | None = None


@dataclass(frozen=True)
class Span:
    start: date
    end: date
    count: int


@dataclass(frozen=True)
class Problem:
    start: date | None
    end: date | None
    positions: tuple[int, ...]
    code: str
    reason: str
    advice: str
    field: str = ""


@dataclass(frozen=True)
class Coverage:
    data: Prepared
    status: str
    days: tuple[Day, ...]
    missing: tuple[Span, ...]
    counts: tuple[int, ...] | None
    issues: tuple[Problem, ...]

    def at(self, day: date) -> Day:
        header = self.data.header
        if not header.range_valid:
            return Day(day, "unknown")
        if not header.start <= day <= header.end:
            return Day(day, "outside")
        i = bisect_left(self.days, day, key=attrgetter("day"))
        if i < len(self.days) and self.days[i].day == day:
            return self.days[i]
        return Day(day, "missing")


def _group(day, rows):
    positions = tuple(r.position for r in rows)
    work = {r.work for r in rows if r.work is not None}
    adjusted = {r.adjusted for r in rows if r.adjusted is not None}
    references = {r.evidence for r in rows if r.adjusted and r.evidence}
    if any(len(values) > 1 for values in (work, adjusted, references)):
        return Day(day, "conflict", positions)
    if any(r.issues for r in rows):
        return Day(day, "insufficient", positions)
    if len(rows) > 1:
        return Day(day, "duplicate", positions)
    return Day(day, "usable", positions, rows[0].work)


_REASONS = {
    "conflict": "同日安排或调休依据冲突",
    "duplicate": "同日安排重复待核",
    "insufficient": "当日资料不足",
}


def _missing(days, start, end):
    # Ordinals allow the sentinel one past date.max without constructing that date.
    cursor = start.toordinal()
    for entry in days:
        stop = entry.day.toordinal()
        if cursor < stop:
            yield Span(date.fromordinal(cursor), date.fromordinal(stop - 1), stop - cursor)
        cursor = stop + 1
    if cursor <= end.toordinal():
        yield Span(date.fromordinal(cursor), end, end.toordinal() + 1 - cursor)


def summarize(data: Prepared) -> Coverage:
    header = data.header
    issues = []
    for issue in data.issues:
        pos = issue.position
        day = data.rows[pos - 1].day if pos else None
        issues.append(Problem(day, day, (pos,) if pos else (), issue.code, issue.reason, issue.advice, issue.field))

    groups = defaultdict(list)
    for row in data.rows:
        if row.day is not None:
            groups[row.day].append(row)
    days = []
    for day in sorted(groups):
        entry = _group(day, groups[day])
        if entry.state in _REASONS:
            issues.append(Problem(day, day, entry.positions, entry.state,
                                  _REASONS[entry.state], "请核对原行和日期依据"))
        if header.range_valid and not header.start <= day <= header.end:
            issues.append(Problem(day, day, entry.positions, "outside", "记录超出覆盖期", "请核对日期和声明范围"))
        else:
            days.append(entry)

    counts, missing = None, ()
    if header.range_valid:
        missing = tuple(_missing(days, header.start, header.end))
        issues.extend(Problem(s.start, s.end, (), "missing", "缺少逐日记录", "请补齐区间内每一天")
                      for s in missing)
        totals = Counter(d.state for d in days)
        counts = ((header.end - header.start).days + 1, totals["usable"], sum(s.count for s in missing),
                  totals["conflict"], totals["insufficient"], totals["duplicate"])
    else:
        issues.append(Problem(None, None, (), "unknown", "覆盖期无法确定", "请核对起止日期"))

    def order(problem):
        if problem.start is None:
            return (2 if problem.positions else 0, None, problem.positions)
        return (1, problem.start, problem.positions)

    issues.sort(key=order)
    status = "资料不完整" if issues else "本次逐日资料齐全，正式日历仍待核"
    return Coverage(data, status, tuple(days), missing, counts, tuple(issues))
