"""Link candidate checks only within the same current draft item."""

from dataclasses import dataclass

from .joint_evidence import Check, Issue, calendar_issue
from .joint_scope import Requirement
from .roster_calendar import Comparison

_PAIR = ("calendar", "roster")


@dataclass(frozen=True)
class Cross:
    days: Comparison | None
    links: tuple[tuple[str, str], ...]
    blockers: tuple[str, ...]
    issues: tuple[Issue, ...]


def compare_related(req: Requirement, checks: tuple[Check, ...]) -> Cross:
    """Reuse the roster comparison and return only issues additional to the checks."""
    links = ()
    if "documents" in req.kinds:
        links = tuple(("documents", kind) for kind in req.kinds if kind != "documents")
    if not all(kind in req.kinds for kind in _PAIR):
        return Cross(None, links, (), ())

    by_kind = {check.kind: check for check in checks}
    day, shift = by_kind["calendar"], by_kind["roster"]
    days = shift.native.days if shift.provided else None
    missing = tuple(f"{c.kind}_not_provided" for c in (day, shift) if not c.provided)
    if missing:
        return Cross(days, links, missing, ())

    issues = []
    if days.natural is None:
        if "zone_mismatch" in days.reasons and "invalid_header" not in day.blockers + shift.blockers:
            # Mixed diagnostics may also refer to obsolete plan parameters.
            advice = days.advice if len(days.reasons) == 1 else "请核对日历和班表表头上的时区名称"
            issues.append(Issue(shift.item_id, _PAIR, "zone_mismatch", 2, _PAIR,
                                (("calendar", ()), ("roster", ())), 0, advice))
        return Cross(days, links, days.reasons, tuple(issues))

    # The calendar check already reports the natural date's own issues.
    blockers = []
    dates = [days.natural]
    if days.natural.state == "outside":
        blockers.append("natural_outside")
    other = days.attributed
    if other is None:
        blockers.append("attribution_unconfirmed")
    elif other is not days.natural:
        dates.append(other)
        if other.state == "outside":
            blockers.append("attributed_outside")
        elif issue := calendar_issue(shift.item_id, other, other.advice):
            issues.append(issue)

    # A target shift may touch the first due instant even if its attribution is unresolved.
    line = shift.native
    hits = tuple(sorted(f.position for f in line.match.facts if f.ref == line.item.ref))
    for evidence in dates:
        if hits and evidence.state == "usable" and evidence.work is False:
            positions = (("calendar", evidence.positions), ("roster", hits))
            issues.append(Issue(shift.item_id, _PAIR, "rest_on_shift", 5, evidence.day,
                                positions, 1, f"{evidence.day} 休息，请向生产部门核实休息日排班"))
    return Cross(days, links, tuple(blockers), tuple(issues))
