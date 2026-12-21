"""Preflight one candidate shift roster against one consistent read of the latest plan."""

from uuid import UUID

from .asset_plan_activation_gaps import read_plan_activation_gaps
from .calendar_coverage import summarize
from .calendar_input import Candidate, prepare
from .roster_coverage import analyze_roster
from .roster_input import Roster, ShiftRow, prepare_roster
from .roster_report import RosterReport, build_roster_report

__all__ = ["Roster", "ShiftRow", "RosterReport", "preflight_plan_roster"]


def preflight_plan_roster(asset_id: UUID, *, roster: Roster, calendar: Candidate | None = None) -> RosterReport:
    data = prepare_roster(roster)
    days = prepare(calendar) if calendar is not None else None
    coverage = analyze_roster(data)
    comparison = summarize(days) if days is not None else None
    gaps = read_plan_activation_gaps(asset_id)
    return build_roster_report(coverage, gaps, comparison)
