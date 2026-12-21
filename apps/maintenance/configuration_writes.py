"""Shared locking and append protocol for the two independent draft sequences."""

from collections.abc import Callable
from dataclasses import dataclass

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

from .applicability_results import Status
from .asset_plan_drafts import _lock_asset, _lock_sources
from .asset_plan_history import AssetRef, _require_version
from .catalog_versions import _check_actor
from .simulation_chain import assert_editable
from .models import AssetPlan
from .trigger_rules import TriggerChange, encode, invalid


def lock_configuration(asset_id, draft_number, expected_review_number, expected_number, actor, change_reason, expected_round):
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
    assert_editable(asset_id, expected_round)
    version = _require_version(ref, None)
    _lock_sources((), version)
    users = get_user_model().objects.select_for_update(no_key=True)
    if not users.filter(pk=actor.pk, is_active=True).exists():
        raise ValidationError("请使用已保存且启用的账号。", code="invalid_actor")
    return ref, version


@dataclass(frozen=True)
class BatchWriter:
    prefix: str
    batch: type
    entry: type
    counter: type
    validate: Callable

    def _prepare(self, view, changes):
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
                raise ValidationError("原配置无法核实。", code=f"{self.prefix}_inconsistent", params={"path": path})
            previous = dict(row.last.values) if row.last else {}
            try:
                result = self.validate(row.item.source.source.item.cadence, change, previous,
                                       needs_confirmation=row.state == "reconfirm_required")
            except ValidationError as exc:
                raise invalid(path + "." + str(exc.params["path"])) from exc
            entries.append(self.entry(
                plan_item_id=pk, previous_id=row.last.entry_id if row.last else None, action=change.action,
                parameters={} if change.action == "clear" else encode(dict(result.values)),
            ))
        return entries

    def append(self, asset, version, review, head, actor, reason, view, changes):
        entries = self._prepare(view, changes)
        judgments = {item.plan_item_id: item for item in review.items.filter(
            plan_item_id__in=[e.plan_item_id for e in entries],
        )}
        previous = self.batch.objects.filter(version=version, number=head).first() if head else None
        batch, = self.batch._writer.bulk_create([self.batch(
            version=version, asset_uuid=asset.id, draft_number=version.number, number=head + 1, review=review,
            review_number=review.number, actor=actor, change_reason=reason, item_count=len(entries),
        )])
        if any(batch.created_at < source.created_at for source in (version, review, previous) if source):
            raise ValidationError("配置时间早于所用依据或上批记录。", code=f"{self.prefix}_time_conflict")
        for entry in entries:
            entry.batch = batch
            entry.judgment = judgments[entry.plan_item_id]
            entry.origin_id = entry.judgment.origin_id
        self.entry._writer.bulk_create(entries)
        if not head:
            self.counter._writer.bulk_create([self.counter(version=version, number=1)])
        elif self.counter._writer.filter(version=version, number=head).update(number=head + 1) != 1:
            raise ValidationError("无法推进配置号。", code=f"{self.prefix}_inconsistent")
