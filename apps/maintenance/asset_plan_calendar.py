"""Check one candidate calendar against one consistent read of the latest plan."""

from uuid import UUID

from .asset_plan_activation_gaps import read_plan_activation_gaps
from .calendar_input import Candidate, DayRow, prepare
from .calendar_report import CalendarReport, build_calendar_report

__all__ = ["Candidate", "DayRow", "CalendarReport", "preflight_plan_calendar"]


def preflight_plan_calendar(asset_id: UUID, *, candidate: Candidate) -> CalendarReport:
    data = prepare(candidate)
    gaps = read_plan_activation_gaps(asset_id)
    return build_calendar_report(data, gaps)
