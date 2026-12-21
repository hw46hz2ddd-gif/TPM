"""Find all facts at the due instant before considering a unique attribution."""

from dataclasses import dataclass
from datetime import date, datetime

from .roster_coverage import RosterCoverage
from .roster_time import TimedRow


@dataclass(frozen=True)
class Fact:
    position: int
    ref: str
    relation: str


@dataclass(frozen=True)
class Match:
    state: str
    facts: tuple[Fact, ...]
    related: tuple[int, ...]
    blockers: tuple[str, ...]
    day: date | None
    basis: str | None
    advice: str


def _facts(coverage, instant):
    for position in coverage.ordered:
        x = coverage.timed.rows[position - 1]
        if x.start > instant:
            break
        if x.state == "inside" and x.row.ref and instant <= x.end:
            relation = "start" if instant == x.start else "end" if instant == x.end else "inside"
            yield Fact(position, x.row.ref, relation)


def _unmatched(rows, facts, instant):
    touching = tuple(x for x in rows if x.state in ("outside", "unknown") and x.start <= instant <= x.end)
    if not rows:
        state, advice = "no_ref", "清单没有该班次引用，请核对计划引用与班表"
    elif touching:
        rows = touching
        states = {x.state for x in rows}
        reasons = []
        if "outside" in states:
            reasons.append("首期涉及的班次超出范围，请扩大覆盖期")
        if "unknown" in states:
            reasons.append("首期涉及的班次范围未定，请核实覆盖边界")
        state, advice = "no_period", "。".join(reasons)
    elif any(x.state == "inside" for x in rows):
        state, advice = "no_period", "该引用在首期无对应时段，请补首期班次记录"
    elif any(x.state == "unknown" for x in rows):
        state, advice = "no_period", "班次范围未定，请核实覆盖边界"
    elif any(x.state == "outside" for x in rows):
        state, advice = "no_period", "该引用的班次超出范围，请扩大覆盖期"
    else:
        state, advice = "unlocated", "该引用仅有无法定位的记录，请补正起止及覆盖边界"
    return Match(state, facts, tuple(x.row.position for x in rows), (state,), None, None, advice)


def _interferes(other: TimedRow, shift: TimedRow, instant: datetime) -> bool:
    u, v = other.start, other.end
    if other.state in ("outside", "unknown"):
        return max(shift.start, u) < min(shift.end, v) or u <= instant <= v
    # A single endpoint can rule out interference but cannot supply an interval.
    if u is not None and v is None:
        return not (u >= shift.end and u > instant)
    if v is not None and u is None:
        return not (v <= shift.start and v < instant)
    return True


def match_shift(coverage: RosterCoverage, ref: str, instant: datetime) -> Match:
    facts = tuple(_facts(coverage, instant))
    rows = coverage.for_ref(ref)
    hits = {f.position for f in facts if f.ref == ref}
    if not hits:
        return _unmatched(rows, facts, instant)

    related = set(hits)
    reasons = {}
    if len(hits) > 1:
        reasons["multiple"] = "请确认首期对应的班次，不能从执行依据原文选班"
    for group in coverage.groups:
        if hits.intersection(group.positions):
            reasons[group.code] = group.reason + "，" + group.advice
    for pair in coverage.pairs:
        if pair.kind == "overlap" and hits.intersection(pair.positions):
            related.update(pair.positions)
            reasons["overlap"] = "请澄清同引用班次冲突"

    selected = [x for x in rows if x.row.position in hits]
    for x in selected:
        if x.day is None:
            for issue in x.issues:
                if issue.field in ("day", "evidence"):
                    reasons[issue.code] = issue.advice
    for other in rows:
        if other.state != "inside" and any(_interferes(other, x, instant) for x in selected):
            related.add(other.row.position)
            reasons["interference"] = "另有同引用记录可能重叠或触及首期，请先澄清起止及覆盖范围"
    day, basis = (None, None) if reasons else (selected[0].day, selected[0].basis)
    return Match("matched", facts, tuple(sorted(related)), tuple(reasons), day, basis,
                 "。".join(reasons.values()) or "仅为本版班表的归属说法，请人工核对")
