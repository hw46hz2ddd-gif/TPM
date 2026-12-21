"""Serialize a simulation with all editors, without holding locks between requests."""

from dataclasses import dataclass
from uuid import UUID

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import transaction

from .asset_plan_drafts import _lock_asset, _lock_sources
from .asset_plan_selection import AssetRef
from .catalog_versions import _check_actor
from .models import AssetPlan, PlanReviewCounter, PlanReviewRound
from .readiness_consistency import ReadCoordinates
from .readiness_results import TemplateRef
from .simulation_chain import SCOPE, RoundKey, conflict, key_for, next_number, read_chain, require_unlocked
from .simulation_preparation import SubmissionVersion, evaluate
from .simulation_snapshot import capture_candidate, pack


@dataclass(frozen=True)
class RoundReceipt:
    key: RoundKey
    state: str
    external_count: int | None
    scope: str = SCOPE


def lock_actor(actor: AbstractBaseUser) -> None:
    _check_actor(actor)
    users = get_user_model().objects.select_for_update(no_key=True)
    if not users.filter(pk=actor.pk, is_active=True).exists():
        raise ValidationError("请使用已保存且启用的账号。", code="invalid_actor", params={"path": "actor"})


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
    lock_actor(actor)
    candidate = capture_candidate(asset_id)
    prepared = evaluate(asset_id, chain, candidate)
    if prepared.expected != expected or candidate.snapshot is None:
        raise ValidationError("送审条件或资料已变化，请刷新。", code="simulation_conflict",
                              params={"blockers": prepared.blockers})
    payload, digest = pack(candidate.snapshot)
    row, = PlanReviewRound._writer.bulk_create([PlanReviewRound(
        plan=plan, version=current, asset_uuid=asset_id, draft_number=current.number, number=number,
        state="pending", submitted_by=actor, payload=payload, digest=digest,
    )])
    if not chain.head:
        PlanReviewCounter._writer.bulk_create([PlanReviewCounter(plan=plan, asset_uuid=asset_id, number=number)])
    elif PlanReviewCounter._writer.filter(plan=plan, number=chain.head).update(number=number) != 1:
        raise conflict()
    return RoundReceipt(key_for(row), row.state, len(prepared.external))
