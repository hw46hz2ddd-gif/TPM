"""Internal maintenance trigger drafts on pinned and reviewed plan selections."""

from dataclasses import replace
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import transaction

from .applicability_history import _changed_fields, review_for, snapshot
from .applicability_results import Status, result_for
from .asset_plan_history import AssetRef, _require_asset, _require_version, _restore_with_items, _versions
from .configuration_writes import BatchWriter, lock_configuration
from .models import TriggerBatch, TriggerCounter, TriggerEntry
from .checklist_catalog import ChecklistResponsible
from .trigger_history import capture, historical_items, trigger_history, verify
from .trigger_results import PreviousDraft, PreviousMatch, TriggerResult, TriggerRow
from .trigger_rules import TriggerChange, assess, validate_change

__all__ = ["TriggerChange", "read_triggers", "trigger_history", "save_triggers"]


def _row(item, change, problem):
    if item.status == "unverified":
        return TriggerRow(item, item.status, problem="该项历史判断无法核实")
    if item.status != Status.APPLICABLE:
        return TriggerRow(item, item.status)
    if problem or (change and change.problem):
        return TriggerRow(item, "unverified", problem=problem or change.problem)
    values = dict(change.values) if change else {}
    result = assess(item.source.source.item.cadence, values)
    state = "empty"
    if values:
        state = "partial" if result.missing else "filled"
        if change.origin.number != item.origin.number:
            state = "reconfirm_required"
    last = replace(change, before=()) if change else None
    return TriggerRow(item, state, result.values, result.missing, result.external, last)


def _not_found():
    return ValidationError("找不到指定配置。", code="trigger_not_found")


def _read(asset, version, latest, captured, number=None):
    draft, rows = _restore_with_items(asset, version)
    history = verify(asset, version, captured, draft, rows)
    row_problem = history.problem
    review = captured[0]
    blockers = []
    if number is not None:
        if type(number) is not int or not 0 < number < 2**31:
            raise _not_found()
        batch = next((b for b in history.batches if b.number == number and not b.problem), None)
        if not batch:
            if any(b.number == number for b in history.batches):
                raise ValidationError("指定配置无法核实。", code="trigger_inconsistent")
            raise _not_found()
        review = review_for(version, batch.review_number)
        blockers.append("historical")
        reviewed = historical_items(version, draft, rows, review)
        # A missing later batch never invalidates an independently complete prefix.
        prefix = [b for b in history.batches if b.number <= number]
        if len(prefix) == number and not any(b.problem for b in prefix):
            row_problem = ""
    else:
        number = history.number
        reviewed = result_for(draft, rows, review, snapshot(version, review, rows)).items
    if not latest:
        blockers.append("old_draft")
    if draft.replacements:
        blockers.append("template_replaced")
    if history.problem:
        blockers.append("history_inconsistent")
    changes = {c.plan_item_id: c for b in reversed(history.batches) if b.number <= number for c in b.changes}
    items, operator = [], []
    for item in reviewed:
        if item.source.source.item.responsible == ChecklistResponsible.OPERATOR:
            operator.append(item)
        else:
            items.append(_row(item, changes.get(item.plan_item_id), row_problem))
    if not items:
        blockers.append("operator_only")
    elif not any(r.item.status == Status.APPLICABLE for r in items):
        excluded = all(r.item.status == Status.EXCLUDED for r in items)
        blockers.append("all_excluded" if excluded else "maintenance_pending")
    result = TriggerResult(asset, draft, review.number if review else 0, number, tuple(blockers),
                           tuple(items), tuple(operator))
    return result, rows


def _with_previous(result, rows):
    n = result.draft_number - 1
    if not n:
        return result
    try:
        version = _require_version(result.asset, n)
        old, previous = _read(result.asset, version, False, capture(version))
    except ValidationError:
        return replace(result, previous=PreviousDraft(n, "unavailable"))
    if "history_inconsistent" in old.blockers or any(i.problem for i in old.items):
        return replace(result, previous=PreviousDraft(n, "unavailable"))
    by_pk = {r.item.plan_item_id: r for r in old.items}
    by_pk.update((i.plan_item_id, TriggerRow(i, "operator")) for i in old.operator)
    by_task = {r.task_id: by_pk[r.pk] for r in previous if r.pk in by_pk}
    matches = tuple(
        PreviousMatch(row.pk, prior, tuple(_changed_fields(prior.item.source, current)))
        for row, current in zip(rows, result.draft.items, strict=True)
        if (prior := by_task.get(row.task_id)) and (prior.state != "operator"
            or current.source.item.responsible == ChecklistResponsible.MAINTENANCE)
    )
    return replace(result, previous=PreviousDraft(n, "available", old.number, matches))


def read_triggers(asset_id: UUID, *, draft_number: int | None = None, number: int | None = None) -> TriggerResult:
    asset = _require_asset(asset_id)
    latest = _versions(asset.id).first()
    version = latest if draft_number is None else _require_version(asset, draft_number)
    if version is None:
        if number is not None:
            raise _not_found()
        return TriggerResult(asset)
    return _with_previous(*_read(asset, version, latest == version, capture(version), number))


_writer = BatchWriter("trigger", TriggerBatch, TriggerEntry, TriggerCounter, validate_change)


@transaction.atomic
def save_triggers(
    asset_id: UUID, *, draft_number: int, expected_review_number: int, expected_number: int,
    changes: tuple[TriggerChange, ...], actor: AbstractBaseUser, change_reason: str,
    expected_round: int = 0,
) -> TriggerResult:
    ref, version = lock_configuration(asset_id, draft_number, expected_review_number, expected_number,
                                      actor, change_reason, expected_round)
    captured = capture(version)
    review, head, _ = captured
    review_number = review.number if review else 0
    if (version.number, review_number, head) != (draft_number, expected_review_number, expected_number):
        raise ValidationError("请刷新勾选稿、复核和配置。", code="trigger_conflict",
                              params={"draft_number": version.number, "review_number": review_number, "number": head})
    if head >= 2**31 - 1:
        raise ValidationError("本稿配置号已达上限。", code="trigger_number_exhausted")
    view, _ = _read(ref, version, True, captured)
    if "template_replaced" in view.blockers:
        raise ValidationError("模板已换版，请先更新勾选稿。", code="trigger_stale_template")
    if "history_inconsistent" in view.blockers:
        raise ValidationError("配置历史无法核实。", code="trigger_inconsistent")
    _writer.append(ref, version, review, head, actor, change_reason.strip(), view, changes)
    return read_triggers(asset_id)
