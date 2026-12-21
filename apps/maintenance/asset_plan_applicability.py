"""Internal per-asset applicability decisions. Review numbers are local to a saved draft."""

from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import transaction

from .applicability_history import applicability_history, review_for, snapshot, with_previous
from .applicability_results import ApplicabilityResult, Judgment, Status, result_for
from .asset_plan_drafts import _lock_asset, _lock_sources
from .asset_plan_history import AssetRef, _require_asset, _require_version, _restore_with_items
from .catalog_versions import _check_actor
from .simulation_chain import assert_editable
from .models import ApplicabilityItem, ApplicabilityReview, AssetPlan
from .template_reviews import _lock_actor, _text

__all__ = ["Judgment", "read_applicability", "save_applicability", "applicability_history"]


def _invalid(path: str, reason: str) -> ValidationError:
    return ValidationError("%(path)s 的判断无效，%(reason)s。", code="invalid_judgment",
                           params={"path": path, "reason": reason})


def _changes(changes, rows) -> dict[int, Judgment]:
    if not isinstance(changes, (tuple, list)) or not changes:
        raise _invalid("changes", "请至少提交一个项目")
    valid = {row.pk for row in rows}
    result = {}
    for index, change in enumerate(changes):
        path = f"changes[{index}]"
        if not isinstance(change, Judgment):
            raise _invalid(path, "格式不正确")
        pk = change.plan_item_id
        if type(pk) is not int or pk not in valid:
            raise _invalid(path + ".plan_item_id", "该明细不在本稿中")
        if pk in result:
            raise _invalid(path + ".plan_item_id", "同一明细重复提交")
        if not isinstance(change.status, str) or change.status not in Status.values:
            raise _invalid(path + ".status", "状态未知")
        if not isinstance(change.note, str) or "\x00" in change.note:
            raise _invalid(path + ".note", "说明格式不正确")
        note = change.note.strip()
        if not note and change.status != Status.PENDING:
            raise _invalid(path + ".note", "缺少适用依据或排除理由")
        result[pk] = Judgment(pk, change.status, note)
    return result


def read_applicability(
    asset_id: UUID, *, draft_number: int | None = None, review_number: int | None = None,
) -> ApplicabilityResult:
    asset = _require_asset(asset_id)
    version = _require_version(asset, draft_number)
    draft, rows = _restore_with_items(asset, version)
    review = review_for(version, review_number)
    decisions = snapshot(version, review, rows)
    return with_previous(result_for(draft, rows, review, decisions), rows)


def _append(version, number, actor, reason, rows, judgments, previous):
    review, = ApplicabilityReview._writer.bulk_create([
        ApplicabilityReview(version=version, number=number, actor=actor, reason=reason, item_count=len(rows))
    ])
    entries = {}
    for row in rows:
        change = judgments.get(row.pk)
        old = previous.get(row.pk)
        if change:
            status, note, origin = change.status, change.note, review
        elif old:
            status, note, origin = old.status, old.note, old.origin
        else:
            status, note, origin = Status.PENDING, "", None
        entries[row.pk] = ApplicabilityItem(
            review=review, plan_item=row, status=status, note=note, origin=origin, is_explicit=change is not None,
        )
    if review.created_at < version.created_at or any(
        item.origin_id and item.origin.created_at > review.created_at for item in entries.values()
    ):
        raise ValidationError("复核时间早于勾选稿或沿用的判断，请核对系统时间后重试。", code="review_time_conflict")
    ApplicabilityItem._writer.bulk_create(list(entries.values()))
    return review, entries


@transaction.atomic
def save_applicability(
    asset_id: UUID, *, draft_number: int, expected_number: int, changes: tuple[Judgment, ...],
    actor: AbstractBaseUser, reason: str,
    expected_round: int = 0,
) -> ApplicabilityResult:
    if type(draft_number) is not int or not 0 < draft_number < 2**31:
        raise ValidationError("勾选稿号无效。", code="invalid_number", params={"path": "draft_number"})
    if type(expected_number) is not int or not 0 <= expected_number < 2**31:
        raise ValidationError("预期复核序号无效。", code="invalid_number", params={"path": "expected_number"})
    reason = _text(reason)
    _check_actor(actor)
    if isinstance(changes, list):
        changes = tuple(changes)

    asset = _lock_asset(asset_id)
    ref = AssetRef(asset.id, asset.asset_code, asset.name)
    if not AssetPlan.objects.select_for_update().filter(asset=asset).exists():
        raise ValidationError("找不到勾选稿。", code="plan_not_found")
    assert_editable(asset_id, expected_round)
    version = _require_version(ref, None)
    _lock_sources((), version)
    _lock_actor(actor)
    latest = review_for(version)
    number = latest.number if latest else 0
    if version.number != draft_number or expected_number != number:
        raise ValidationError("请重新读取最新的勾选稿和复核记录。", code="review_conflict",
                              params={"draft_number": version.number, "review_number": number})
    draft, rows = _restore_with_items(ref, version)
    if draft.replacements:
        raise ValidationError("模板已换版，请先更新勾选稿。", code="review_stale_template")
    previous = snapshot(version, latest, rows)
    if number == 2**31 - 1:
        raise ValidationError("本稿复核序号已达上限。", code="review_number_exhausted")
    judgments = _changes(changes, rows)
    review, entries = _append(version, number + 1, actor, reason, rows, judgments, previous)
    return with_previous(result_for(draft, rows, review, entries), rows)
