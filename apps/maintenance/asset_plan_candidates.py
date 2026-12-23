"""Check the current draft against the supplied plan candidates without changing it."""

from uuid import UUID

from .calendar_input import Candidate
from .document_input import DocumentList
from .joint_input import prepare_candidates
from .joint_report import JointReport, assemble
from .joint_sources import build_sections, read_sources
from .roster_input import Roster
from .signal_input import SignalList

__all__ = ["JointReport", "preflight_plan_candidates"]


def preflight_plan_candidates(
    asset_id: UUID,
    *,
    calendar: Candidate | None = None,
    roster: Roster | None = None,
    documents: DocumentList | None = None,
    signals: SignalList | None = None,
) -> JointReport:
    """Keep input lists stable while copied. Omitted categories are never reused."""
    inputs = prepare_candidates(calendar=calendar, roster=roster, documents=documents, signals=signals)
    sources = read_sources(asset_id, inputs)
    sections = build_sections(inputs, sources)
    return assemble(sources, sections)
