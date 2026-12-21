"""Per-asset operator inspection drafts. Never schedules or activates tasks."""

from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import transaction

from .applicability_history import snapshot
from .applicability_results import Status, result_for
from .asset_plan_history import AssetRef, _restore_with_items
from .asset_plan_triggers import _row
from .checklist_catalog import ChecklistResponsible
from .configuration_writes import BatchWriter, lock_configuration
from .inspection_history import Captured, capture, verify
from .inspection_rules import validate_inspection
from .inspection_results import InspectionResult
from .models import AssetPlanVersion, InspectionBatch, InspectionCounter, InspectionEntry
from .trigger_rules import TriggerChange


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


_writer = BatchWriter("inspection", InspectionBatch, InspectionEntry, InspectionCounter, validate_inspection)


@transaction.atomic
def save_inspections(
    asset_id: UUID, *, draft_number: int, expected_review_number: int, expected_number: int,
    changes: tuple[TriggerChange, ...], actor: AbstractBaseUser, change_reason: str,
) -> InspectionResult:
    ref, version = lock_configuration(asset_id, draft_number, expected_review_number, expected_number,
                                      actor, change_reason)
    captured = capture(version)
    review, head, _ = captured
    if head == expected_number == 2**31 - 1:
        raise ValidationError("本稿点检配置号已达上限。", code="inspection_number_exhausted")
    view = _current(ref, version, captured)
    if "history_inconsistent" in view.blockers:
        raise ValidationError("点检历史无法核实。", code="inspection_inconsistent")
    if (version.number, view.review_number, head) != (draft_number, expected_review_number, expected_number):
        raise ValidationError("请刷新勾选稿、复核和点检配置。", code="inspection_conflict",
                              params={"draft_number": version.number, "review_number": view.review_number,
                                      "number": head})
    if "template_replaced" in view.blockers:
        raise ValidationError("模板已换版，请先更新勾选稿。", code="inspection_stale_template")
    _writer.append(ref, version, review, head, actor, change_reason.strip(), view, changes)
    return _current(ref, version, capture(version))
