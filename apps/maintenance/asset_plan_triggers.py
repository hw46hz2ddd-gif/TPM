"""Internal maintenance trigger drafts on pinned and reviewed plan selections."""

from dataclasses import replace
from uuid import UUID

from django.core.exceptions import ValidationError

from .applicability_history import _changed_fields, review_for, snapshot
from .applicability_results import Status, result_for
from .asset_plan_history import _require_asset, _require_version, _restore_with_items, _versions
from .checklist_catalog import ChecklistResponsible
from .trigger_history import capture, trigger_history, verify
from .trigger_results import PreviousDraft, PreviousMatch, TriggerResult, TriggerRow
from .trigger_rules import assess


def _row(item, change, problem):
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
        # A missing later batch never invalidates an independently complete prefix.
        prefix = [b for b in history.batches if b.number <= number]
        if len(prefix) == number and not any(b.problem for b in prefix):
            row_problem = ""
    else:
        number = history.number
    if not latest:
        blockers.append("old_draft")
    if draft.replacements:
        blockers.append("template_replaced")
    if history.problem:
        blockers.append("history_inconsistent")
    view = result_for(draft, rows, review, snapshot(version, review, rows))
    changes = {c.plan_item_id: c for b in reversed(history.batches) if b.number <= number for c in b.changes}
    items, operator = [], []
    for item in view.items:
        if item.source.source.item.responsible == ChecklistResponsible.OPERATOR:
            operator.append(item)
        else:
            items.append(_row(item, changes.get(item.plan_item_id), row_problem))
    if not items:
        blockers.append("operator_only")
    elif not view.maintenance.applicable:
        blockers.append("maintenance_pending" if view.maintenance.pending else "all_excluded")
    result = TriggerResult(asset, draft, view.number, number, tuple(blockers), tuple(items), tuple(operator))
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
