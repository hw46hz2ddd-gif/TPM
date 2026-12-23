"""Snapshot optional candidate lists before the joint preflight reads business data."""

from dataclasses import dataclass

from . import calendar_input, document_input, roster_input, signal_input


@dataclass(frozen=True)
class Inputs:
    calendar: calendar_input.Prepared | None
    roster: roster_input.PreparedRoster | None
    documents: document_input.Prepared | None
    signals: signal_input.Prepared | None


def prepare_candidates(
    *,
    calendar: calendar_input.Candidate | None = None,
    roster: roster_input.Roster | None = None,
    documents: document_input.DocumentList | None = None,
    signals: signal_input.SignalList | None = None,
) -> Inputs:
    """The caller must keep all supplied inputs stable until copying finishes."""
    return Inputs(
        calendar=calendar_input.prepare(calendar) if calendar is not None else None,
        roster=roster_input.prepare_roster(roster) if roster is not None else None,
        documents=document_input.prepare_documents(documents) if documents is not None else None,
        signals=signal_input.prepare_signals(signals) if signals is not None else None,
    )
