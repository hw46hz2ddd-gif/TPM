"""Internal draft-only reasons for not requiring a maintenance plan."""

from uuid import UUID

from .applicability_history import review_for, snapshot
from .applicability_results import Status, result_for
from .asset_plan_history import _require_asset, _require_version, _restore_with_items, _versions
from .checklist_catalog import ChecklistResponsible
from .exemption_results import ExemptionResult


def _eligibility(asset, version, latest, review):
    draft, rows = _restore_with_items(asset, version)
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


def read_exemption(asset_id: UUID, *, draft_number: int | None = None) -> ExemptionResult:
    asset = _require_asset(asset_id)
    latest = _versions(asset.id).first()
    version = latest if draft_number is None else _require_version(asset, draft_number)
    if version is None:
        return ExemptionResult(asset)
    return _eligibility(asset, version, version == latest, review_for(version))
