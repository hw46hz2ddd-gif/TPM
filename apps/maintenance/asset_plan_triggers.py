"""Internal maintenance trigger drafts on pinned and reviewed plan selections."""

from dataclasses import replace
from uuid import UUID

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import transaction

from .applicability_history import _changed_fields, review_for, snapshot
from .applicability_results import Status, result_for
from .asset_plan_drafts import _lock_asset, _lock_sources
from .asset_plan_history import AssetRef, _require_asset, _require_version, _restore_with_items, _versions
from .catalog_versions import _check_actor
from .models import AssetPlan, TriggerBatch, TriggerCounter, TriggerEntry
from .checklist_catalog import ChecklistResponsible
from .trigger_history import capture, historical_items, trigger_history, verify
from .trigger_results import PreviousDraft, PreviousMatch, TriggerResult, TriggerRow
from .trigger_rules import TriggerChange, assess, encode, invalid, validate_change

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


def _prepare(view, changes):
    if not isinstance(changes, (tuple, list)) or not changes:
        raise invalid("changes")
    allowed = {row.item.plan_item_id: row for row in view.items if row.item.status == Status.APPLICABLE}
    entries = []
    for index, change in enumerate(changes):
        path = f"changes[{index}]"
        if not isinstance(change, TriggerChange):
            raise invalid(path)
        pk = change.plan_item_id
        if type(pk) is not int or pk not in allowed:
            raise invalid(path + ".plan_item_id")
        row = allowed.pop(pk)
        if row.problem:
            raise ValidationError("原配置无法核实。", code="trigger_inconsistent", params={"path": path})
        previous = dict(row.last.values) if row.last else {}
        try:
            result = validate_change(row.item.source.source.item.cadence, change, previous,
                                     needs_confirmation=row.state == "reconfirm_required")
        except ValidationError as exc:
            raise invalid(path + "." + str(exc.params["path"])) from exc
        entries.append(TriggerEntry(
            plan_item_id=pk, previous_id=row.last.entry_id if row.last else None, action=change.action,
            parameters={} if change.action == "clear" else encode(dict(result.values)),
        ))
    return entries


def _append(asset, version, review, head, actor, reason, entries):
    judgments = {item.plan_item_id: item for item in review.items.filter(
        plan_item_id__in=[e.plan_item_id for e in entries],
    )}
    previous = version.trigger_batches.filter(number=head).first() if head else None
    batch, = TriggerBatch._writer.bulk_create([TriggerBatch(
        version=version, asset_uuid=asset.id, draft_number=version.number, number=head + 1, review=review,
        review_number=review.number, actor=actor, change_reason=reason, item_count=len(entries),
    )])
    if any(batch.created_at < source.created_at for source in (version, review, previous) if source):
        raise ValidationError("配置时间早于所用依据或上批记录。", code="trigger_time_conflict")
    for entry in entries:
        entry.batch = batch
        entry.judgment = judgments[entry.plan_item_id]
        entry.origin_id = entry.judgment.origin_id
    TriggerEntry._writer.bulk_create(entries)
    if not head:
        TriggerCounter._writer.bulk_create([TriggerCounter(version=version, number=1)])
    elif TriggerCounter._writer.filter(version=version, number=head).update(number=head + 1) != 1:
        raise ValidationError("无法推进配置号。", code="trigger_inconsistent")


@transaction.atomic
def save_triggers(
    asset_id: UUID, *, draft_number: int, expected_review_number: int, expected_number: int,
    changes: tuple[TriggerChange, ...], actor: AbstractBaseUser, change_reason: str,
) -> TriggerResult:
    for field, value, minimum in (("draft_number", draft_number, 1),
                                  ("expected_review_number", expected_review_number, 0),
                                  ("expected_number", expected_number, 0)):
        if type(value) is not int or not minimum <= value < 2**31:
            raise ValidationError("版本号无效。", code="invalid_number", params={"path": field})
    if not isinstance(change_reason, str) or not change_reason.strip() or "\x00" in change_reason:
        raise invalid("change_reason")
    _check_actor(actor)
    asset = _lock_asset(asset_id)
    ref = AssetRef(asset.id, asset.asset_code, asset.name)
    if not AssetPlan.objects.select_for_update().filter(asset=asset).exists():
        raise ValidationError("请先建勾选稿。", code="plan_not_found")
    version = _require_version(ref, None)
    _lock_sources((), version)
    users = get_user_model().objects.select_for_update(no_key=True)
    if not users.filter(pk=actor.pk, is_active=True).exists():
        raise ValidationError("请使用已保存且启用的账号。", code="invalid_actor")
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
    entries = _prepare(view, changes)
    _append(asset, version, review, head, actor, change_reason.strip(), entries)
    return read_triggers(asset_id)
