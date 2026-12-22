"""One view of the draft, the last review and both sets of effective templates."""

from dataclasses import dataclass
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import connection

from .activation_baseline import Baseline, read_baseline
from .activation_comparison import GapReport, build_report
from .asset_plan_readiness import DraftFacts, _read_facts
from .document_source import Ledger, read_ledger
from .read_evidence import ReadEvidence, collect
from .readiness_consistency import _coordinates
from .simulation_consistency import SimulationCoordinates, _chain, _sequences, consistent_read


def _read_once(asset_id: UUID) -> tuple[DraftFacts, Baseline]:
    return _read_facts(asset_id), read_baseline(asset_id)


def _payload(evidence: ReadEvidence, baseline: Baseline):
    if baseline.summary is None:
        return None
    # The digest alone does not tell us whether the observed payload was valid.
    key = baseline.summary.key
    return next(row.payload for _, rows in evidence.chains for row in rows if row.pk == key.round_id)


@dataclass(frozen=True)
class _Point:
    coordinates: SimulationCoordinates
    baseline: Baseline
    payload: object

    def includes(self, evidence: ReadEvidence, facts: DraftFacts, baseline: Baseline) -> bool:
        draft = self.coordinates.draft
        return (self.coordinates.includes(evidence) and draft.matches(facts.report)
                and all(numbers == (draft.round_no, draft.review_number) for numbers in evidence.review_numbers)
                and all(active == draft.effective for pk, active in evidence.effective if pk == draft.draft_id)
                and self.baseline == baseline and self.payload == _payload(evidence, baseline))


def _point(asset_id: UUID) -> _Point:
    draft = _coordinates(asset_id)
    sequences = _sequences(draft)
    # Re-evaluate the tail in this attempt. A new draft can omit an original template.
    with collect() as evidence:
        baseline = read_baseline(asset_id)
    chain, = evidence.chains
    coords = SimulationCoordinates(draft, sequences, _chain(*chain), baseline.templates)
    return _Point(coords, baseline, _payload(evidence, baseline))


def _checked_gaps(asset_id: UUID) -> GapReport:
    return _checked_pair(asset_id, with_ledger=False)[0]


def _same_asset(report: GapReport, ledger: Ledger) -> bool:
    asset = report.current.header.asset
    return (asset.id, asset.asset_code, asset.name) == (ledger.id, ledger.asset_code, ledger.name)


def _documents_changed() -> ValidationError:
    return ValidationError("读取期间设备台账或计划资料已发生变化，请刷新后重新预检。", code="documents_changed")


def _checked_pair(asset_id: UUID, *, with_ledger: bool) -> tuple[GapReport, Ledger | None]:
    for _ in range(2):
        before = _point(asset_id)
        first = read_ledger(asset_id) if with_ledger else None
        with collect() as evidence:
            facts, baseline = _read_once(asset_id)
            used = read_ledger(asset_id) if with_ledger else None
        matches = before.includes(evidence, facts, baseline)
        # A source failure can hide every report coordinate except the draft number.
        if matches and facts.report.problems:
            matches = _read_facts(asset_id) == facts
        # Keep the legacy short circuit. Joint reads always finish both observations.
        if not matches and not with_ledger:
            continue
        after = _point(asset_id)
        last = read_ledger(asset_id) if with_ledger else None
        if matches and before == after and first == used == last:
            report = build_report(facts, baseline)
            if used is None or _same_asset(report, used):
                return report, used
    if with_ledger:
        raise _documents_changed()
    raise ValidationError("读取期间设备计划资料已变化，请刷新后重试。", code="activation_gaps_changed")


def consistent_gaps(asset_id: UUID) -> GapReport:
    if connection.vendor == "postgresql" and (connection.in_atomic_block or not connection.get_autocommit()):
        return _checked_gaps(asset_id)
    return consistent_read(asset_id, number=None, read=lambda: build_report(*_read_once(asset_id)))


def consistent_document_source(asset_id: UUID) -> tuple[GapReport, Ledger]:
    if connection.vendor == "postgresql" and (connection.in_atomic_block or not connection.get_autocommit()):
        report, ledger = _checked_pair(asset_id, with_ledger=True)
        assert ledger is not None
        return report, ledger

    def read_pair() -> tuple[GapReport, Ledger]:
        for _ in range(2):
            report = build_report(*_read_once(asset_id))
            ledger = read_ledger(asset_id)
            if _same_asset(report, ledger):
                return report, ledger
        raise _documents_changed()

    return consistent_read(asset_id, number=None, read=read_pair)
