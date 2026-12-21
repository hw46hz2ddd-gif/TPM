"""Per-asset operator inspection drafts. Never schedules or activates tasks."""

from .applicability_history import snapshot
from .applicability_results import Status, result_for
from .asset_plan_history import AssetRef, _restore_with_items
from .asset_plan_triggers import _row
from .checklist_catalog import ChecklistResponsible
from .inspection_history import Captured, verify
from .inspection_results import InspectionResult
from .models import AssetPlanVersion


def _current(asset: AssetRef, version: AssetPlanVersion, captured: Captured) -> InspectionResult:
    draft, rows = _restore_with_items(asset, version)
    history = verify(asset, version, captured, draft, rows)
    review = captured[0]
    reviewed = result_for(draft, rows, review, snapshot(version, review, rows)).items
    changes = {c.plan_item_id: c for b in reversed(history.batches) for c in b.changes}
    # Only verified inspection values reach the common row presentation.
    items = tuple(_row(i, changes.get(i.plan_item_id), history.problem) for i in reviewed
                  if i.source.source.item.responsible == ChecklistResponsible.OPERATOR)
    blockers = []
    if history.problem:
        blockers.append("history_inconsistent")
    if draft.replacements:
        blockers.append("template_replaced")
    if not items:
        blockers.append("no_operator")
    elif not any(r.item.status == Status.APPLICABLE for r in items):
        excluded = all(r.item.status == Status.EXCLUDED for r in items)
        blockers.append("all_excluded" if excluded else "operator_pending")
    return InspectionResult(asset, draft, review.number if review else 0, history.number, tuple(blockers), items)
