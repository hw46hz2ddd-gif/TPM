"""One evaluation shared by the read service and the locked submission path."""

from dataclasses import dataclass
from uuid import UUID

from django.core.exceptions import ValidationError

from .asset_plan_history import AssetRef, _restore
from .readiness_consistency import ReadCoordinates, _coordinates
from .readiness_results import ReadinessReport, TemplateRef
from .simulation_chain import SCOPE, Chain, RoundKey, checked_snapshot, key_for, next_number, read_chain
from .simulation_changes import has_changes, selection_key
from .simulation_snapshot import Candidate, capture_candidate, pack


@dataclass(frozen=True)
class SubmissionVersion:
    asset: AssetRef
    plan_id: int
    coordinates: ReadCoordinates
    templates: tuple[TemplateRef, ...]
    evidence_digest: str
    latest_key: RoundKey | None
    state: str


@dataclass(frozen=True)
class Preparation:
    report: ReadinessReport
    latest_key: RoundKey | None
    state: str
    locked: bool
    edit_round: int | None
    expected: SubmissionVersion | None
    changed: bool | None
    external: tuple[tuple[int, str], ...]
    blockers: tuple[str, ...]
    scope: str = SCOPE


def _changed(last, current):
    try:
        return has_changes(checked_snapshot(last), current)
    except ValidationError:
        # The draft FK, unlike the payload, was independently verified by the chain.
        try:
            original = _restore(current.header.asset, last.version)
        except ValidationError:
            return None
        if selection_key(original.items) != selection_key(r.source for r in current.rows):
            return True
        return None


def evaluate(asset_id: UUID, chain: Chain, candidate: Candidate) -> Preparation:
    report, snap = candidate.report, candidate.snapshot
    last = chain.latest
    latest_key = key_for(last) if last else None
    state = last.state if last else "unverified" if chain.problem else "none"
    locked = bool(chain.pending or chain.problem)
    expected = changed = None
    blockers = []
    if chain.problem:
        blockers.append("simulation_inconsistent")
    elif chain.pending:
        blockers.append("simulation_locked")
    if snap is None:
        blockers.append(candidate.problem or report.state)
    elif not locked:
        if last:
            changed = _changed(last, snap)
            if changed is not True:
                blockers.append("simulation_unchanged" if changed is False else "simulation_change_unverified")
        try:
            next_number(chain.head)
        except ValidationError as exc:
            blockers.append(exc.code)
        if not blockers:
            point = _coordinates(asset_id)
            h = snap.header
            if (point.matches(report) and point.draft_id == h.version_id and point.review_id == h.review_id
                    and point.approval_id == h.approval_id
                    and all((tail[0] if tail else None) == pk for tail, pk in (
                        (point.config_tail, h.config_id), (point.inspection_tail, h.inspection_id),
                        (point.exemption_tail, h.exemption_id)))):
                expected = SubmissionVersion(report.asset, h.plan_id, point, report.templates, pack(snap)[1],
                                             latest_key, state)
            else:
                blockers.append("evidence_inconsistent")
    return Preparation(report, latest_key, state, locked, None if locked else chain.head,
                       expected, changed, report.external, tuple(blockers))


def prepare_once(asset_id: UUID) -> Preparation:
    candidate = capture_candidate(asset_id)
    return evaluate(asset_id, read_chain(asset_id), candidate)
