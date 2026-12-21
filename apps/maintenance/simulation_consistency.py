"""One database view across the live draft, the submission, and its original templates."""

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.db.models import Q

from .asset_plan_selection import _current_numbers
from .models import AssetPlanVersion, PlanReviewCounter, PlanReviewRound
from .readiness_consistency import ReadCoordinates, _coordinates
from .simulation_chain import checked_snapshot
from .simulation_history import ReviewDetail
from .simulation_preparation import Preparation


@dataclass(frozen=True)
class SimulationCoordinates:
    draft: ReadCoordinates
    counters: tuple
    head: tuple
    rounds: tuple
    templates: tuple

    def matches(self, value):
        if isinstance(value, Preparation):
            return self.draft.matches(value.report)
        if isinstance(value, ReviewDetail):
            now = value.current
            if now.asset != self.draft.asset or now.draft_number != self.draft.draft_number:
                return False
            current = dict(self.templates)
            return all(n is None or current.get(pk) == n for pk, _, n in now.templates)
        return True


@dataclass(frozen=True)
class Observation[T]:
    value: T
    evidence: SimulationCoordinates


def coordinates(asset_id: UUID, number: int | None) -> SimulationCoordinates:
    draft = _coordinates(asset_id)
    # Keep raw identifiers even when the public result intentionally hides a damaged count.
    counters = tuple(AssetPlanVersion.objects.filter(pk=draft.draft_id).values_list(
        "trigger_counter__pk", "inspection_counter__pk", "exemption_counter__pk"))
    claim = Q(plan__asset_id=asset_id) | Q(asset_uuid=asset_id)
    head = tuple(PlanReviewCounter.objects.filter(claim).order_by("pk").values_list(
        "pk", "plan_id", "asset_uuid", "number"))
    rows = PlanReviewRound.objects.filter(
        claim | Q(version__plan__asset_id=asset_id) | Q(decision__asset_uuid=asset_id)
    ).order_by("pk")
    rounds = tuple(rows.values_list(
        "pk", "plan_id", "asset_uuid", "version_id", "draft_number", "number", "state", "digest",
        "submitted_at", "submitted_by_id", "decision__pk", "decision__asset_uuid", "decision__number",
        "decision__action", "decision__actor_id", "decision__decided_at", "decision__note",
    ))
    templates = ()
    if type(number) is int and 0 < number < 2**31:
        submitted = rows.filter(number=number, plan__asset_id=asset_id, asset_uuid=asset_id).first()
        if submitted:
            try:
                original = checked_snapshot(submitted)
            except ValidationError:
                pass  # No original template IDs can be trusted.
            else:
                keys = {row.source.template_id for row in original.rows}
                templates = tuple(sorted(_current_numbers(list(keys)).items()))
    return SimulationCoordinates(draft, counters, head, rounds, templates)


def checked_read[T](asset_id: UUID, *, number: int | None, read: Callable[[], Observation[T]]) -> T:
    for _ in range(2):
        before = coordinates(asset_id, number)
        try:
            observed = read()
        except ValidationError as exc:
            if exc.code == "simulation_not_found" and before != coordinates(asset_id, number):
                continue
            raise
        after = coordinates(asset_id, number)
        if before == observed.evidence == after and before.matches(observed.value):
            return observed.value
    raise ValidationError("读取期间送审资料已变化，请刷新重试。", code="simulation_changed")


def consistent_read[T](asset_id: UUID, *, number: int | None, read: Callable[[], Observation[T]]) -> T:
    postgres = connection.vendor == "postgresql"
    if postgres and (connection.in_atomic_block or not connection.get_autocommit()):
        return checked_read(asset_id, number=number, read=read)
    if connection.in_atomic_block:
        return read().value
    with transaction.atomic():
        if postgres:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        return read().value
