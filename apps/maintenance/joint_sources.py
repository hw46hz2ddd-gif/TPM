"""Read the latest plan once and build the submitted reports from that evidence."""

from dataclasses import dataclass
from uuid import UUID

from .activation_consistency import consistent_document_source
from .asset_plan_activation_gaps import GapReport, read_plan_activation_gaps
from .calendar_report import CalendarReport, build_calendar_report
from .document_pages import analyze_pages
from .document_report import DocumentReport, build_document_report
from .document_source import Ledger
from .joint_input import Inputs
from .roster_coverage import analyze_roster
from .roster_report import RosterReport, build_roster_report
from .signal_catalog import build_catalog
from .signal_report import SignalReport, build_signal_report


@dataclass(frozen=True)
class Sources:
    gaps: GapReport
    ledger: Ledger | None


@dataclass(frozen=True)
class Sections:
    calendar: CalendarReport | None
    roster: RosterReport | None
    documents: DocumentReport | None
    signals: SignalReport | None


def read_sources(asset_id: UUID, inputs: Inputs) -> Sources:
    if inputs.documents is None:
        return Sources(read_plan_activation_gaps(asset_id), None)
    gaps, ledger = consistent_document_source(asset_id)
    return Sources(gaps, ledger)


def build_sections(inputs: Inputs, src: Sources) -> Sections:
    calendar = roster = documents = signals = None
    if inputs.calendar is not None:
        calendar = build_calendar_report(inputs.calendar, src.gaps)
    if inputs.roster is not None:
        coverage = calendar.coverage if calendar is not None else None
        roster = build_roster_report(analyze_roster(inputs.roster), src.gaps, coverage)
    if inputs.documents is not None:
        assert src.ledger is not None
        documents = build_document_report(analyze_pages(inputs.documents), src.gaps, src.ledger)
    if inputs.signals is not None:
        signals = build_signal_report(build_catalog(inputs.signals), src.gaps)
    return Sections(calendar, roster, documents, signals)
