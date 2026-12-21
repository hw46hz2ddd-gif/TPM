"""Order evidence by instant without losing source positions or parallel shifts."""

from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from operator import itemgetter

from .roster_input import PreparedRoster
from .roster_time import Span, TimedRoster, TimedRow, resolve_times


@dataclass(frozen=True)
class Problem:
    code: str
    positions: tuple[int, ...]
    reason: str
    advice: str
    field: str = ""
    span: Span | None = None


@dataclass(frozen=True)
class Group(Problem):
    """All statements for one reference and one identical interval."""


@dataclass(frozen=True)
class Pair:
    kind: str
    positions: tuple[int, int]
    start: datetime
    end: datetime


@dataclass(frozen=True)
class RosterCoverage:
    timed: TimedRoster
    ordered: tuple[int, ...]
    unlocated: tuple[int, ...]
    gaps: tuple[Span, ...] | None
    groups: tuple[Group, ...]
    pairs: tuple[Pair, ...]
    issues: tuple[Problem, ...]
    counts: tuple[int, int]
    affected: tuple[tuple[str, tuple[int, ...]], ...]
    index: tuple[tuple[str, tuple[int, ...]], ...]
    notice: str

    def for_ref(self, ref: str) -> tuple[TimedRow, ...]:
        i = bisect_left(self.index, ref, key=itemgetter(0))
        if i == len(self.index) or self.index[i][0] != ref:
            return ()
        return tuple(self.timed.rows[p - 1] for p in self.index[i][1])


def _gaps(bounds, ordered):
    cursor = bounds.start
    for shift in ordered:
        if shift.state != "inside" or not shift.row.ref:
            continue
        if cursor < shift.start:
            yield Span(cursor, shift.start)
        cursor = max(cursor, shift.end)
    if cursor < bounds.end:
        yield Span(cursor, bounds.end)


def _group(rows):
    stated = {x.row.day for x in rows if x.row.day}
    evidence = {x.row.evidence for x in rows if x.row.evidence}
    if len(stated) > 1:
        code, reason = "day_conflict", "归属冲突"
    elif any(x.day is None for x in rows):
        code, reason = "insufficient", "归属资料不足"
    elif len(evidence) > 1:
        code, reason = "different_evidence", "重复待核，依据不同"
    else:
        code, reason = "duplicate", "重复待核"
    return Group(code, tuple(x.row.position for x in rows), reason, "请逐行澄清归属和来源依据",
                 span=Span(rows[0].start, rows[0].end))


def _relations(located):
    # Sweep distinct intervals. Tied endpoints stay active for handovers.
    intervals = defaultdict(list)
    for x in located:
        if x.row.ref:
            intervals[x.start, x.end, x.row.ref].append(x)
    groups, pairs, active = [], [], []
    for (start, end, ref), rows in intervals.items():
        if len(rows) > 1:
            groups.append(_group(rows))
        active = [prior for prior in active if prior[0].end >= start]
        for prior in active:
            stop = min(prior[0].end, end)
            kind = "handover" if start == stop else "overlap" if prior[0].row.ref == ref else "parallel"
            for a in prior:
                for b in rows:
                    pairs.append(Pair(kind, (a.row.position, b.row.position), start, stop))
        active.append(rows)
    return tuple(groups), tuple(pairs)


def analyze_roster(data: PreparedRoster) -> RosterCoverage:
    timed = resolve_times(data)
    keyed = defaultdict(list)
    located, unlocated = [], []
    for x in timed.rows:
        if x.row.ref:
            keyed[x.row.ref].append(x.row.position)
        if x.start and x.end and x.start < x.end:
            located.append(x)
        else:
            unlocated.append(x.row.position)
    index = tuple((k, tuple(keyed[k])) for k in sorted(keyed))
    located.sort(key=lambda x: (x.start, x.end, x.row.ref or "", x.row.position))
    ordered = tuple(x.row.position for x in located)
    gaps = tuple(_gaps(timed.bounds, located)) if timed.bounds else None
    issues = [Problem(i.code, (i.position,) if i.position else (), i.reason, i.advice, i.field)
              for i in timed.issues]
    for gap in gaps or ():
        issues.append(Problem("gap", (), "未提供班次记录", "请核对该时段的班表资料，不能据此推断停工", span=gap))
    groups, pairs = _relations(located)
    issues.extend(groups)
    for pair in pairs:
        if pair.kind == "overlap":
            issues.append(Problem("overlap", pair.positions, "班次冲突", "请澄清同引用交叠的完整班次",
                                  span=Span(pair.start, pair.end)))
    affected = defaultdict(set)
    for issue in issues:
        if issue.positions:
            affected[issue.code].update(issue.positions)
    by_code = tuple((k, tuple(sorted(affected[k]))) for k in sorted(affected))
    notice = "仅描述已提供的班次，无法判断整期是否排齐"
    if unlocated:
        notice += "。另有无法定位的记录"
    return RosterCoverage(timed, ordered, tuple(unlocated), gaps, groups, pairs, tuple(issues),
                          (len(data.rows), len(ordered)), by_code, index, notice)
