"""Determine editability from round ownership and decisions, independent of content."""

from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db.models import Q

from . import read_evidence
from .models import PlanReviewCounter, PlanReviewRound

if TYPE_CHECKING:
    from .simulation_snapshot import Snapshot

MAX_ROUND = 2**31 - 1
SCOPE = "仅模拟核对，未批准、未生效、不可派工"


@dataclass(frozen=True)
class RoundKey:
    asset_id: UUID
    number: int
    round_id: int


def key_for(row: PlanReviewRound) -> RoundKey:
    return RoundKey(row.asset_uuid, row.number, row.pk)


@dataclass(frozen=True)
class Chain:
    head: int
    latest: PlanReviewRound | None
    pending: PlanReviewRound | None
    entries: tuple[PlanReviewRound, ...]
    missing_ranges: tuple[tuple[int, int], ...]
    problem: str
    disputed: tuple[int, ...]


def _belongs(row, asset_id):
    if not (row.asset_uuid == row.plan.asset_id == asset_id and row.version.plan_id == row.plan_id
            and row.draft_number == row.version.number and row.version.created_at <= row.submitted_at):
        return False
    decision = getattr(row, "decision", None)
    if row.state == "pending":
        return decision is None
    return bool(decision and decision.asset_uuid == asset_id and decision.number == row.number
                and decision.action == row.state and row.state in ("returned", "checked")
                and decision.decided_at >= row.submitted_at and "\x00" not in decision.note
                and decision.note.strip() == decision.note and (row.state == "checked" or decision.note))


def chain_sources(asset_id: UUID):
    claim = Q(plan__asset_id=asset_id) | Q(asset_uuid=asset_id)
    counters = list(PlanReviewCounter.objects.filter(claim).select_related("plan").order_by("pk"))
    rows = PlanReviewRound.objects.filter(
        claim | Q(version__plan__asset_id=asset_id) | Q(decision__asset_uuid=asset_id)
    ).select_related("plan", "version", "decision").order_by("number", "pk")
    return counters, rows


def read_chain(asset_id: UUID) -> Chain:
    counters, rows = chain_sources(asset_id)
    if (evidence := read_evidence.current.get()) is not None:
        # Use the same evaluated rows as the ownership and decision checks, including disputed rows.
        evidence.chains.append((counters, tuple(rows)))
    head, problem = 0, ""
    if counters:
        if len(counters) == 1 and counters[0].asset_uuid == counters[0].plan.asset_id == asset_id:
            head = counters[0].number
        else:
            problem = "counter_ownership"
    entries, missing, disputed = [], [], []
    expected = 1
    for row in rows:
        local = row.plan.asset_id == asset_id
        if local:
            if expected < row.number <= head:
                missing.append((expected, row.number - 1))
            expected = row.number + 1
        if not _belongs(row, asset_id) or (row.state == "pending" and row.number != head):
            problem = "round_ownership_or_decision"
            if local:
                disputed.append(row.number)
            continue
        if entries:
            previous = entries[-1]
            if (previous.state == "pending" or previous.draft_number > row.draft_number
                    or previous.decision.decided_at > row.submitted_at):
                problem = "round_order"
        entries.append(row)
    if expected <= head:
        missing.append((expected, head))
    if missing or expected != head + 1:
        problem = problem or "counter_mismatch"
    latest = entries[-1] if entries and not problem else None
    pending = latest if latest and latest.state == "pending" else None
    return Chain(head, latest, pending, tuple(entries), tuple(missing), problem, tuple(disputed))


def checked_snapshot(row: PlanReviewRound) -> "Snapshot":
    from .simulation_snapshot import unpack

    snap = unpack(row.payload, row.digest)
    h = snap.header
    if ((h.asset.id, h.plan_id, h.version_id, h.draft_number)
            != (row.asset_uuid, row.plan_id, row.version_id, row.draft_number)
            or h.created_at > row.submitted_at):
        raise ValidationError("送审快照归属无法核实。", code="simulation_snapshot_invalid")
    return snap


def require_unlocked(chain: Chain) -> None:
    if chain.problem:
        raise ValidationError("送审记录无法核实，请人工核查。", code="simulation_inconsistent",
                              params={"problem": chain.problem, "missing": chain.missing_ranges})
    if chain.pending:
        raise ValidationError("整稿待审，暂不能编辑或重送。", code="simulation_locked",
                              params={"round": chain.head})


def conflict():
    return ValidationError("送审资料已变化，请刷新后重试。", code="simulation_conflict")


def assert_editable(asset_id: UUID, expected_round: int) -> Chain:
    if type(expected_round) is not int or not 0 <= expected_round < 2**31:
        raise ValidationError("预期送审轮次无效。", code="invalid_number", params={"path": "expected_round"})
    chain = read_chain(asset_id)
    require_unlocked(chain)
    if expected_round != chain.head:
        raise conflict()
    return chain


def next_number(head: int) -> int:
    if head >= MAX_ROUND:
        raise ValidationError("送审轮号已达上限。", code="simulation_exhausted")
    return head + 1
