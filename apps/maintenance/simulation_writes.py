"""Serialize a simulation with all editors, without holding locks between requests."""

from dataclasses import dataclass, replace
from uuid import UUID

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import transaction

from .asset_plan_drafts import _lock_asset, _lock_sources
from .asset_plan_selection import AssetRef
from .catalog_versions import _check_actor
from .models import AssetPlan, MaintenanceTemplate, PlanItem, PlanReviewCounter, PlanReviewDecision, PlanReviewRound
from .readiness_consistency import ReadCoordinates
from .readiness_results import TemplateRef
from .simulation_chain import (
    SCOPE, RoundKey, checked_snapshot, conflict, key_for, next_number, read_chain, require_unlocked,
)
from .simulation_preparation import SubmissionVersion, evaluate
from .simulation_snapshot import capture_candidate, pack


@dataclass(frozen=True)
class RoundReceipt:
    key: RoundKey
    state: str
    external_count: int | None
    scope: str = SCOPE


def lock_actor(actor: AbstractBaseUser) -> int:
    _check_actor(actor)
    users = get_user_model().objects.select_for_update(no_key=True)
    pk = actor.pk
    if not _pk(pk) or not users.filter(pk=pk, is_active=True).exists():
        raise ValidationError("请使用已保存且启用的账号。", code="invalid_actor", params={"path": "actor"})
    return pk


def _number(value, *, minimum=1, maximum=2**31):
    return type(value) is int and minimum <= value < maximum


def _pk(value):
    return _number(value, maximum=2**63)


def _valid_key(key):
    return (type(key) is RoundKey and type(key.asset_id) is UUID
            and _number(key.number) and _pk(key.round_id))


def _valid_version(token):
    if type(token) is not SubmissionVersion or type(token.coordinates) is not ReadCoordinates:
        return False
    p = token.coordinates
    if not (type(token.asset) is AssetRef and type(p.asset) is AssetRef
            and type(p.asset.id) is UUID and type(token.asset.id) is UUID and type(p.catalog_id) is UUID
            and _pk(token.plan_id) and _pk(p.draft_id) and _pk(p.approval_id) and _pk(p.review_id)
            and _number(p.draft_number) and _number(p.review_number) and _number(p.round_no)
            and type(token.state) is str and type(token.evidence_digest) is str
            and type(token.templates) is tuple and type(p.effective) is tuple
            and (token.latest_key is None or _valid_key(token.latest_key))):
        return False
    for n, tail in ((p.config_number, p.config_tail), (p.inspection_number, p.inspection_tail),
                    (p.exemption_number, p.exemption_tail)):
        if not _number(n, minimum=0) or not (tail is None or (
                type(tail) is tuple and len(tail) == 2 and _pk(tail[0]) and _number(tail[1]))):
            return False
    return (all(type(t) is TemplateRef and type(t.template_id) is UUID and _number(t.number)
                and _number(t.current_number) for t in token.templates)
            and all(type(pair) is tuple and len(pair) == 2 and type(pair[0]) is UUID
                    and _number(pair[1]) for pair in p.effective))


def _require_order(stamp, *previous):
    if stamp < max(previous):
        raise ValidationError("服务器时间早于已有记录，请核对时钟后重试。", code="simulation_clock_conflict")


def _lock_plan(asset_id):
    asset = _lock_asset(asset_id)
    plan = AssetPlan.objects.select_for_update().filter(asset=asset).first()
    chain = read_chain(asset_id)
    if chain.problem:
        require_unlocked(chain)
    if not plan:
        raise conflict()
    current = plan.versions.order_by("-number").first()
    return plan, chain, current


@transaction.atomic
def submit_plan_review(asset_id: UUID, *, expected: SubmissionVersion, actor: AbstractBaseUser) -> RoundReceipt:
    if not _valid_version(expected):
        raise ValidationError("送审版本无效，请刷新。", code="invalid_simulation_version", params={"path": "expected"})
    plan, chain, current = _lock_plan(asset_id)
    require_unlocked(chain)
    number = next_number(chain.head)
    _lock_sources((), current)
    actor_id = lock_actor(actor)
    candidate = capture_candidate(asset_id)
    prepared = evaluate(asset_id, chain, candidate)
    if prepared.expected != expected or candidate.snapshot is None:
        raise ValidationError("送审条件或资料已变化，请刷新。", code="simulation_conflict",
                              params={"blockers": prepared.blockers})
    payload, digest = pack(candidate.snapshot)
    row, = PlanReviewRound._writer.bulk_create([PlanReviewRound(
        plan=plan, version=current, asset_uuid=asset_id, draft_number=current.number, number=number,
        state="pending", submitted_by_id=actor_id, payload=payload, digest=digest,
    )])
    _require_order(row.submitted_at, current.created_at,
                   chain.latest.decision.decided_at if chain.latest else current.created_at)
    if not chain.head:
        PlanReviewCounter._writer.bulk_create([PlanReviewCounter(plan=plan, asset_uuid=asset_id, number=number)])
    elif PlanReviewCounter._writer.filter(plan=plan, number=chain.head).update(number=number) != 1:
        raise conflict()
    return RoundReceipt(key_for(row), row.state, len(prepared.external))


def _finish(row, action):
    if PlanReviewRound._writer.filter(pk=row.pk, state="pending").update(state=action) != 1:
        raise conflict()


def _unchanged(asset_id, original):
    live = capture_candidate(asset_id).snapshot
    if live is None or live.header.asset.id != original.header.asset.id:
        return False
    # Renaming the same asset is display-only. Compare encoded datetimes, including their zone.
    header = replace(live.header, asset=original.header.asset)
    return pack(replace(live, header=header))[1] == pack(original)[1]


@transaction.atomic
def decide_plan_review(
    asset_id: UUID, *, key: RoundKey, action: str, actor: AbstractBaseUser, note: str = "",
) -> RoundReceipt:
    if not _valid_key(key) or key.asset_id != asset_id:
        raise conflict()
    if (type(action) is not str or action not in ("returned", "checked")
            or type(note) is not str or "\x00" in note or (action == "returned" and not note.strip())):
        raise ValidationError("请选择模拟核对完成或填写理由后退回。", code="invalid_simulation_decision")
    _, chain, current = _lock_plan(asset_id)
    row = chain.pending
    if not row or key_for(row) != key:
        raise conflict()
    sources = PlanItem.objects.filter(version_id__in=(current.pk, row.version_id)).values(
        "template_item__version__template_id")
    list(MaintenanceTemplate.objects.select_for_update().filter(pk__in=sources).order_by("pk").values_list("pk"))
    actor_id = lock_actor(actor)
    try:
        snapshot = checked_snapshot(row)
    except ValidationError:
        snapshot = None
    if action == "checked" and (snapshot is None or not _unchanged(asset_id, snapshot)):
        raise ValidationError("送审依据变化或损坏，请说明理由后退回。", code="simulation_return_only")
    decision, = PlanReviewDecision._writer.bulk_create([PlanReviewDecision(
        round=row, asset_uuid=asset_id, number=row.number, actor_id=actor_id, action=action, note=note.strip(),
    )])
    _require_order(decision.decided_at, row.submitted_at)
    _finish(row, action)
    return RoundReceipt(key, action, len(snapshot.external) if snapshot else None)
