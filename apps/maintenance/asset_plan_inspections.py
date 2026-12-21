"""Per-asset operator inspection drafts. Never schedules or activates tasks."""

from dataclasses import replace
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import transaction

from .applicability_history import _changed_fields, review_for, snapshot
from .applicability_results import Status, result_for
from .asset_plan_history import AssetRef, _require_asset, _require_version, _restore_with_items, _versions
from .asset_plan_triggers import _row
from .checklist_catalog import ChecklistResponsible
from .configuration_writes import BatchWriter, lock_configuration
from .inspection_history import Captured, capture, inspection_history, verify
from .inspection_rules import validate_inspection
from .inspection_results import InspectionResult
from .models import AssetPlanVersion, InspectionBatch, InspectionCounter, InspectionEntry
from .trigger_history import historical_items
from .trigger_results import PreviousDraft, PreviousMatch, TriggerRow
from .trigger_rules import TriggerChange


__all__ = ["TriggerChange", "inspection_history", "read_inspections", "save_inspections"]


def _not_found():
    return ValidationError("找不到指定点检配置。", code="inspection_not_found")


def _read(asset, version, captured, *, latest=True, number=None):
    draft, rows = _restore_with_items(asset, version)
    history = verify(asset, version, captured, draft, rows)
    review = captured[0]
    problem = history.problem
    blockers = []
    batches = history.batches
    if number is None:
        number = history.number
        reviewed = result_for(draft, rows, review, snapshot(version, review, rows)).items
    else:
        if type(number) is not int or not 0 < number < 2**31:
            raise _not_found()
        batches = tuple(b for b in batches if b.number is not None and b.number <= number)
        if not batches or batches[0].number != number:
            if history.problem:
                raise ValidationError("指定点检批次无法核实。", code="inspection_inconsistent")
            raise _not_found()
        batch = batches[0]
        if any(c.problem for c in batch.changes):
            raise ValidationError("指定点检批次无法核实。", code="inspection_inconsistent")
        review = review_for(version, batch.review_number)
        reviewed = tuple(historical_items(version, draft, rows, review))
        blockers.append("historical")
        problem = ""
    changes = {c.plan_item_id: c for b in reversed(batches) for c in b.changes}
    # Only verified inspection values reach the common row presentation.
    items = tuple(_row(i, changes.get(i.plan_item_id), problem) for i in reviewed
                  if i.source.source.item.responsible == ChecklistResponsible.OPERATOR)
    if not latest:
        blockers.append("old_draft")
    if history.problem:
        blockers.append("history_inconsistent")
    if draft.replacements:
        blockers.append("template_replaced")
    if not items:
        blockers.append("no_operator")
    elif not any(r.item.status == Status.APPLICABLE for r in items):
        excluded = all(r.item.status == Status.EXCLUDED for r in items)
        blockers.append("all_excluded" if excluded else "operator_pending")
    result = InspectionResult(asset, draft, review.number if review else 0, number, tuple(blockers), items)
    return result, rows, reviewed


def _current(asset: AssetRef, version: AssetPlanVersion, captured: Captured) -> InspectionResult:
    return _read(asset, version, captured)[0]


def _with_previous(result, rows):
    n = result.draft.summary.number - 1
    if not n:
        return result
    unavailable = PreviousDraft(n, "unavailable")
    try:
        version = _require_version(result.asset, n)
        old, previous, reviewed = _read(result.asset, version, capture(version), latest=False)
    except ValidationError as exc:
        if getattr(exc, "code", None) not in ("plan_not_found", "plan_inconsistent", "review_inconsistent"):
            raise
        return replace(result, previous=unavailable)
    if old.number is None or any(row.problem for row in old.items):
        return replace(result, previous=unavailable)
    by_pk = {row.item.plan_item_id: row for row in old.items}
    for item in reviewed:
        if item.plan_item_id not in by_pk:
            # Report a role change without importing maintenance evidence or notes.
            by_pk[item.plan_item_id] = TriggerRow(replace(item, note="", origin=None), "maintenance")
    by_task = {row.task_id: by_pk[row.pk] for row in previous}
    current = {row.item.plan_item_id: row.item.source for row in result.items}
    matches = tuple(
        PreviousMatch(row.pk, prior, tuple(_changed_fields(prior.item.source, current[row.pk])))
        for row in rows if row.pk in current and (prior := by_task.get(row.task_id))
    )
    return replace(result, previous=PreviousDraft(n, "available", old.number, matches))


def read_inspections(
    asset_id: UUID, *, draft_number: int | None = None, number: int | None = None,
) -> InspectionResult:
    asset = _require_asset(asset_id)
    latest = _versions(asset.id).first()
    version = latest if draft_number is None else _require_version(asset, draft_number)
    if version is None:
        if number is not None:
            raise _not_found()
        return InspectionResult(asset)
    result, rows, _ = _read(asset, version, capture(version), latest=version == latest, number=number)
    return _with_previous(result, rows)


_writer = BatchWriter("inspection", InspectionBatch, InspectionEntry, InspectionCounter, validate_inspection)


@transaction.atomic
def save_inspections(
    asset_id: UUID, *, draft_number: int, expected_review_number: int, expected_number: int,
    changes: tuple[TriggerChange, ...], actor: AbstractBaseUser, change_reason: str,
    expected_round: int = 0,
) -> InspectionResult:
    ref, version = lock_configuration(asset_id, draft_number, expected_review_number, expected_number,
                                      actor, change_reason, expected_round)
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
    return read_inspections(asset_id)
