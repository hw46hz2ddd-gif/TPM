"""Keep each required comparison and its progress tied to one draft item."""

from dataclasses import dataclass
from datetime import date

from .calendar_coverage import Day
from .calendar_report import TrialLine
from .document_compare import PRIORITY, Line as DocumentLine
from .joint_scope import Scope
from .joint_sources import Sections
from .roster_calendar import DayEvidence
from .roster_coverage import RosterCoverage
from .roster_match import Match
from .roster_report import Line as RosterLine
from .signal_compare import SignalResult


@dataclass(frozen=True)
class Issue:
    item_id: int
    kinds: tuple[str, ...]
    code: str
    cause: int
    target: date | tuple[str, str] | None
    positions: tuple[tuple[str, tuple[int, ...]], ...]
    native_order: int
    advice: str


@dataclass(frozen=True)
class Check:
    item_id: int
    kind: str
    provided: bool
    progress: str
    native: TrialLine | RosterLine | DocumentLine | SignalResult | None
    issues: tuple[Issue, ...]
    blockers: tuple[str, ...]


def _issue(item_id, kind, code, cause, positions, order, advice, target=None) -> Issue:
    return Issue(item_id, (kind,), code, cause, target, ((kind, positions),), order, advice)


_DAY_CAUSES = {"conflict": 1, "missing": 6, "duplicate": 7, "insufficient": 7}


def calendar_issue(item_id: int, day: Day | DayEvidence, advice: str) -> Issue | None:
    """Use the same day and code for a calendar lookup and a shift's attributed date."""
    cause = _DAY_CAUSES.get(day.state)
    if cause is None:
        return None
    return _issue(item_id, "calendar", day.state, cause, day.positions, 1, advice, day.day)


def _calendar(line: TrialLine) -> Check:
    item_id = line.item.gap.item_id
    blockers = line.item.blockers
    issues = ()
    progress = "blocked"
    if line.first is not None:
        day = line.first.day
        if day is None:
            blockers = ("conversion_failed",)
        elif day.state == "outside":
            blockers = ("outside",)
        else:
            progress = "done" if day.state in ("usable", "missing") else "partial"
            if issue := calendar_issue(item_id, day, line.advice):
                issues = (issue,)
    elif "ref_mismatch" in blockers and not {"invalid_header", "reconfirm"}.intersection(blockers):
        issues = (_issue(item_id, "calendar", "ref_mismatch", 2, (), 0, line.advice),)
        progress = "partial"
    return Check(item_id, "calendar", True, progress, line, issues, blockers)


_SHIFT_CAUSES = {
    "day_conflict": 1, "overlap": 1, "multiple": 3, "interference": 4,
    "no_ref": 6, "no_period": 6,
}


def _shift_evidence(code: str, match: Match, coverage: RosterCoverage, hits: set[int]):
    if match.state != "matched":
        return match.related, match.advice
    if code == "multiple":
        return tuple(sorted(hits)), "请确认首期对应的班次，不能从执行依据原文选班"
    rows = coverage.timed.rows
    if code == "interference":
        positions = tuple(p for p in match.related if p in hits or rows[p - 1].state != "inside")
        return positions, "请核实同引用异常记录的起止时刻及覆盖范围"

    # Coverage retains each group's, pair's and individual row's diagnostics.
    positions = set()
    advice = {}
    for issue in coverage.issues:
        if issue.code != code or not hits.intersection(issue.positions):
            continue
        if issue.field:
            row = rows[issue.positions[0] - 1]
            if issue.field not in ("day", "evidence") or row.day is not None:
                continue
        if code == "day_conflict":
            positions.update(p for p in issue.positions if rows[p - 1].row.day is not None)
        else:
            positions.update(issue.positions)
        advice[issue.advice] = None
    return tuple(sorted(positions)), "。".join(advice)


def _roster(line: RosterLine, coverage: RosterCoverage) -> Check:
    item_id = line.item.schedule.item_id
    match = line.match
    if match is None:
        return Check(item_id, "roster", True, "blocked", line, (), line.item.blockers)
    # no_period also describes a shift cut off by the declared coverage edge.
    if match.state == "no_period":
        states = {coverage.timed.rows[p - 1].state for p in match.related}
        if "inside" not in states:
            reasons = tuple(s for s in ("outside", "unknown") if s in states)
            return Check(item_id, "roster", True, "blocked", line, (), reasons)
    progress = "done" if match.day or match.state in ("no_ref", "no_period") else "partial"
    hits = {f.position for f in match.facts if f.ref == line.item.ref}
    issues = []
    for order, code in enumerate(match.blockers):
        positions, advice = _shift_evidence(code, match, coverage, hits)
        issues.append(_issue(item_id, "roster", code, _SHIFT_CAUSES.get(code, 7), positions, order, advice))
    return Check(item_id, "roster", True, progress, line, tuple(issues), match.blockers)


_DOCUMENT_CAUSES = {
    "conflict": 1, "inapplicable": 2, "different": 2, "maker": 2,
    "ambiguous": 3, "affected": 4, "absent": 6, "incomplete": 7, "insufficient": 7,
}


def _document(line: DocumentLine, valid: bool) -> Check:
    item = line.item
    blockers = []
    if item.reconfirm:
        blockers.append("reconfirm")
    if not valid:
        blockers.append("invalid_header")
    if not item.key or not item.model:
        blockers.append("incomplete")
    if line.location is None and line.relation == "unknown":
        return Check(item.gap.item_id, "documents", True, "blocked", line, (), tuple(blockers))
    unresolved = any(side is None or side.state in ("affected", "ambiguous", "unknown")
                     for side in (line.plan_side, line.ledger_side))
    progress = "partial" if unresolved else "done"
    # Without a unique page, individual makers' claims remain in the native groups.
    ambiguous = line.primary == "ambiguous"
    issues = tuple(_issue(item.gap.item_id, "documents", f.code, _DOCUMENT_CAUSES[f.code],
                          f.positions, PRIORITY.index(f.code), f.advice)
                   for f in line.findings if f.code in _DOCUMENT_CAUSES
                   and not (ambiguous and f.code in ("conflict", "maker")))
    return Check(item.gap.item_id, "documents", True, progress, line, issues, tuple(blockers))


_SIGNAL_CAUSES = {2: 1, 3: 2, 4: 3, 5: 4, 6: 7, 7: 7, 8: 6, 9: 6, 10: 6, 11: 2}


def _signal(result: SignalResult) -> Check:
    item_id = result.item.gap.item_id
    if result.matches is None:
        blockers = tuple(dict.fromkeys(f.code for f in result.findings))
        return Check(item_id, "signals", True, "blocked", result, (), blockers)
    progress = "partial" if any(f.rank in (4, 5, 6, 7) for f in result.findings) else "done"
    issues = tuple(_issue(item_id, "signals", f.code, _SIGNAL_CAUSES[f.rank], f.positions, f.rank, f.advice)
                   for f in result.findings if not (f.rank == 8 and result.matches.possible))
    if result.rank == 12:
        positions = tuple(row.position for row in result.matches.untagged)
        issues = (_issue(item_id, "signals", "ownership", 7, positions, 12, result.ownership_advice),)
    return Check(item_id, "signals", True, progress, result, issues, ())


def collect_checks(scope: Scope, sections: Sections) -> tuple[Check, ...]:
    """Project each supplied report by plan item, preserving the scope's order."""
    by_kind = {}
    if calendar := sections.calendar:
        by_kind["calendar"] = {line.item.gap.item_id: _calendar(line) for line in calendar.lines}
    if roster := sections.roster:
        by_kind["roster"] = {line.item.schedule.item_id: _roster(line, roster.coverage) for line in roster.lines}
    if docs := sections.documents:
        by_kind["documents"] = {line.item.gap.item_id: _document(line, docs.catalog.data.header.valid)
                                for line in docs.lines}
    if signals := sections.signals:
        by_kind["signals"] = {result.item.gap.item_id: _signal(result) for result in signals.items}
    checks = []
    for req in scope.rows:
        item_id = req.row.item.plan_item_id
        for kind in req.kinds:
            if kind in by_kind:
                checks.append(by_kind[kind][item_id])
            else:
                checks.append(Check(item_id, kind, False, "na", None, (), ()))
    return tuple(checks)
