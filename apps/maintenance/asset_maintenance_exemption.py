"""Internal draft-only reasons for not requiring a maintenance plan."""

from dataclasses import replace
from uuid import UUID

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import transaction

from .applicability_history import review_for, snapshot
from .applicability_results import Status, result_for
from .asset_plan_drafts import _lock_asset, _lock_sources
from .asset_plan_history import AssetRef, _require_asset, _require_version, _restore_with_items, _versions
from .catalog_versions import _check_actor
from .simulation_chain import assert_editable
from .checklist_catalog import ChecklistResponsible
from .exemption_history import basis, exemption_history, load_chain, read_exemption_record, verify_chain
from .exemption_results import ExemptionResult, PreviousDraft
from .models import AssetPlan, ExemptionCounter, ExemptionRecord
from .template_reviews import _text

__all__ = ["read_exemption", "save_exemption", "exemption_history", "read_exemption_record"]


def _eligibility(asset, version, latest, review, draft, rows):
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


def _assess(asset, version, latest, chain, review):
    draft, rows = _restore_with_items(asset, version)
    result = _eligibility(asset, version, latest, review, draft, rows)
    history = verify_chain(asset, version, chain, draft, rows)
    last = history.entries[0] if history.entries else None
    problem = history.problem or (last.problem if last else "")
    if last and last.record and last.record.review_number > result.review_number:
        problem = "当前复核号早于记录所用复核"
    if problem:
        return replace(result, state="damaged", number=history.number, problem=problem,
                       blockers=(*result.blockers, "history_damaged"))
    if not last:
        return result
    record = last.record
    result = replace(result, number=history.number, latest=record)
    if record.action == ExemptionRecord.Action.WITHDRAW:
        return replace(result, state="withdrawn")
    if draft.replacements:
        return replace(result, state="template_replaced")
    if basis(result.excluded) != basis(record.excluded):
        return replace(result, state="reconfirm_required")
    return replace(result, state="recorded", current=record)


def _with_previous(result):
    number = result.draft_number - 1
    if number <= 0:
        return result
    asset = result.asset
    try:
        version = _require_version(asset, number)
        old = _assess(asset, version, False, load_chain(asset, version), review_for(version))
        previous = PreviousDraft(number, "unavailable" if old.problem else old.state, old.latest)
    except ValidationError:
        previous = PreviousDraft(number, "unavailable", None)
    return replace(result, previous=previous)


def read_exemption(asset_id: UUID, *, draft_number: int | None = None) -> ExemptionResult:
    asset = _require_asset(asset_id)
    latest = _versions(asset.id).first()
    version = latest if draft_number is None else _require_version(asset, draft_number)
    if version is None:
        return ExemptionResult(asset)
    result = _assess(asset, version, version == latest, load_chain(asset, version), review_for(version))
    return _with_previous(result)


def _input_text(path, value, *, empty=False):
    if empty and isinstance(value, str) and not value:
        return ""
    if not empty:
        try:
            return _text(value)
        except ValidationError:
            pass
    raise ValidationError("%(path)s 的内容不符合本次操作要求。", code="invalid_text", params={"path": path})


def _validate_action(result, action):
    if result.problem:
        raise ValidationError("无法核实豁免历史，%(problem)s。", code="exemption_inconsistent",
                              params={"number": result.number, "problem": result.problem})
    if result.draft.replacements:
        raise ValidationError("模板已换版，请先另存新稿。", code="exemption_stale_template")
    if action != "withdraw" and not result.can_record:
        raise ValidationError("请先核对适用或待确认的维护项。", code="exemption_ineligible",
                              params={"blockers": result.blockers})
    allowed = {
        "unrecorded": ("record",),
        "withdrawn": ("record",),
        "recorded": ("correct", "withdraw"),
        "reconfirm_required": ("reconfirm", "withdraw"),
    }
    if not isinstance(action, str) or action not in allowed[result.state]:
        raise ValidationError("操作与当前记录不符。", code="invalid_action", params={"path": "action"})


@transaction.atomic
def save_exemption(
    asset_id: UUID, *, draft_number: int, expected_review_number: int, expected_number: int,
    action: str, actor: AbstractBaseUser, change_reason: str = "", reason: str = "", reference: str = "",
    expected_round: int = 0,
) -> ExemptionResult:
    for path, value, minimum in (("draft_number", draft_number, 1),
                                 ("expected_review_number", expected_review_number, 0),
                                 ("expected_number", expected_number, 0)):
        if type(value) is not int or not minimum <= value < 2**31:
            raise ValidationError("%(path)s 的序号无效。", code="invalid_number", params={"path": path})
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
        raise ValidationError("请使用已保存且启用的账号。", code="invalid_actor", params={"path": "actor"})
    chain = load_chain(ref, version)
    review = review_for(version)
    head, events = chain
    review_number = review.number if review else 0
    if (version.number, review_number, head) != (draft_number, expected_review_number, expected_number):
        raise ValidationError("勾选稿、复核或豁免记录已变化，请重新读取。", code="exemption_conflict",
                              params={"draft_number": version.number, "review_number": review_number, "number": head})
    if head >= 2**31 - 1:
        raise ValidationError("本稿记录号已达上限。", code="exemption_number_exhausted")
    result = _assess(ref, version, True, chain, review)
    _validate_action(result, action)
    previous = events[-1] if events else None
    withdraw = action == ExemptionRecord.Action.WITHDRAW
    event, = ExemptionRecord._writer.bulk_create([ExemptionRecord(
        version=version, asset_uuid=ref.id, draft_number=version.number, number=head + 1, review=review,
        review_number=review_number, previous=previous, actor=actor, action=action,
        reason=_input_text("reason", reason, empty=withdraw),
        reference=_input_text("reference", reference, empty=withdraw),
        change_reason=_input_text("change_reason", change_reason),
    )])
    if any(event.created_at < source.created_at for source in (version, review, previous) if source):
        raise ValidationError("保存时间早于勾选稿、复核或前条记录。", code="exemption_time_conflict")
    if not head:
        ExemptionCounter._writer.bulk_create([ExemptionCounter(version=version, number=1)])
    elif ExemptionCounter._writer.filter(version=version, number=head).update(number=head + 1) != 1:
        raise ValidationError("无法推进本稿记录号。", code="exemption_inconsistent")
    return read_exemption(asset_id)
