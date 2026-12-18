"""Internal maintenance trigger drafts on pinned and reviewed plan selections."""

from uuid import UUID

from django.core.exceptions import ValidationError

from .applicability_history import review_for, snapshot
from .applicability_results import Status, result_for
from .asset_plan_history import _require_asset, _require_version, _restore_with_items, _versions
from .checklist_catalog import ChecklistResponsible
from .trigger_results import TriggerResult, TriggerRow
from .trigger_rules import assess


def _current(asset, version, latest, review):
    draft, rows = _restore_with_items(asset, version)
    view = result_for(draft, rows, review, snapshot(version, review, rows))
    blockers = []
    if not latest:
        blockers.append("old_draft")
    if draft.replacements:
        blockers.append("template_replaced")
    items, operator = [], []
    for item in view.items:
        source = item.source.source.item
        if source.responsible == ChecklistResponsible.OPERATOR:
            operator.append(item)
        elif item.status != Status.APPLICABLE:
            items.append(TriggerRow(item, item.status))
        else:
            gaps = assess(source.cadence, {})
            items.append(TriggerRow(item, "empty", gaps.values, gaps.missing, gaps.external))
    if not items:
        blockers.append("operator_only")
    elif not view.maintenance.applicable:
        blockers.append("maintenance_pending" if view.maintenance.pending else "all_excluded")
    return TriggerResult(asset, draft, view.number, 0, tuple(blockers), tuple(items), tuple(operator))


def read_triggers(asset_id: UUID, *, draft_number: int | None = None, number: int | None = None) -> TriggerResult:
    asset = _require_asset(asset_id)
    latest = _versions(asset.id).first()
    version = latest if draft_number is None else _require_version(asset, draft_number)
    if number is not None:
        raise ValidationError("找不到指定配置。", code="trigger_not_found")
    if version is None:
        return TriggerResult(asset)
    return _current(asset, version, latest == version, review_for(version))
