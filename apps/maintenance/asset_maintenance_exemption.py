"""Internal draft-only reasons for not requiring a maintenance plan."""

from dataclasses import replace
from uuid import UUID

from django.core.exceptions import ValidationError

from .applicability_history import review_for, snapshot
from .applicability_results import Status, result_for
from .asset_plan_history import _require_asset, _require_version, _restore_with_items, _versions
from .checklist_catalog import ChecklistResponsible
from .exemption_history import basis, exemption_history, load_chain, read_exemption_record, verify_chain
from .exemption_results import ExemptionResult, PreviousDraft
from .models import ExemptionRecord

__all__ = ["read_exemption", "exemption_history", "read_exemption_record"]


def _eligibility(asset, version, latest, review, draft, rows):
    decisions = snapshot(version, review, rows)
    view = result_for(draft, rows, review, decisions)
    maintenance = [i for i in view.items if i.source.source.item.responsible == ChecklistResponsible.MAINTENANCE]
    blockers = []
    if not latest:
        blockers.append("old_draft")
    if draft.replacements:
        blockers.append("template_replaced")
    if view.maintenance.applicable:
        blockers.append("maintenance_required")
    if view.maintenance.pending:
        blockers.append("maintenance_pending")
    return ExemptionResult(
        asset, draft, view.number, blockers=tuple(blockers),
        applicable=tuple(i for i in maintenance if i.status == Status.APPLICABLE),
        pending=tuple(i for i in maintenance if i.status == Status.PENDING),
        excluded=tuple(i for i in maintenance if i.status == Status.EXCLUDED),
        operator_pending=tuple(i for i in view.pending if i.source.source.item.responsible == ChecklistResponsible.OPERATOR),
    )


def _assess(asset, version, latest, chain, review):
    draft, rows = _restore_with_items(asset, version)
    result = _eligibility(asset, version, latest, review, draft, rows)
    history = verify_chain(asset, version, chain, draft, rows)
    last = history.entries[0] if history.entries else None
    problem = history.problem or (last.problem if last else "")
    if last and last.record and last.record.review_number > result.review_number:
        problem = "当前复核号早于记录所用复核"
    if problem:
        return replace(result, state="damaged", number=history.number, problem=problem,
                       blockers=(*result.blockers, "history_damaged"))
    if not last:
        return result
    record = last.record
    result = replace(result, number=history.number, latest=record)
    if record.action == ExemptionRecord.Action.WITHDRAW:
        return replace(result, state="withdrawn")
    if draft.replacements:
        return replace(result, state="template_replaced")
    if basis(result.excluded) != basis(record.excluded):
        return replace(result, state="reconfirm_required")
    return replace(result, state="recorded", current=record)


def _with_previous(result):
    number = result.draft_number - 1
    if number <= 0:
        return result
    asset = result.asset
    try:
        version = _require_version(asset, number)
        old = _assess(asset, version, False, load_chain(asset, version), review_for(version))
        previous = PreviousDraft(number, "unavailable" if old.problem else old.state, old.latest)
    except ValidationError:
        previous = PreviousDraft(number, "unavailable", None)
    return replace(result, previous=previous)


def read_exemption(asset_id: UUID, *, draft_number: int | None = None) -> ExemptionResult:
    asset = _require_asset(asset_id)
    latest = _versions(asset.id).first()
    version = latest if draft_number is None else _require_version(asset, draft_number)
    if version is None:
        return ExemptionResult(asset)
    result = _assess(asset, version, version == latest, load_chain(asset, version), review_for(version))
    return _with_previous(result)
