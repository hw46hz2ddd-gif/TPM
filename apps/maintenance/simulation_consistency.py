"""One database view across the live draft, the submission, and its original templates."""

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import connection, transaction

from .models import AssetPlanVersion
from .read_evidence import ReadEvidence, collect
from .readiness_consistency import ReadCoordinates, _coordinates
from .simulation_chain import chain_sources, checked_snapshot
from .simulation_history import ReviewDetail, template_versions
from .simulation_preparation import Preparation


def _round(row):
    decision = getattr(row, "decision", None)
    outcome = None if decision is None else (
        decision.pk, decision.asset_uuid, decision.number, decision.action,
        decision.actor_id, decision.decided_at, decision.note,
    )
    return (row.pk, row.plan_id, row.plan.asset_id, row.asset_uuid, row.version_id, row.version.plan_id,
            row.version.number, row.version.created_at, row.draft_number, row.number, row.state, row.digest,
            row.submitted_at, row.submitted_by_id, outcome)


def _chain(counters, rows):
    head = tuple((c.pk, c.plan_id, c.plan.asset_id, c.asset_uuid, c.number) for c in counters)
    return head, tuple(_round(row) for row in rows)


@dataclass(frozen=True)
class SimulationCoordinates:
    draft: ReadCoordinates
    sequences: tuple
    chain: tuple
    templates: tuple

    def includes(self, evidence: ReadEvidence):
        d = self.draft
        identity = (d.asset, d.draft_id, d.draft_number, d.catalog_id, d.approval_id)
        return (all(actual == identity for actual in evidence.drafts)
                and all(actual in self.sequences for actual in evidence.sequences)
                and all(_chain(*actual) == self.chain for actual in evidence.chains))

    def matches(self, value):
        if isinstance(value, Preparation):
            return self.draft.matches(value.report) and (
                value.expected is None or value.expected.coordinates == self.draft)
        if isinstance(value, ReviewDetail):
            now = value.current
            return (now.asset == self.draft.asset and now.draft_number == self.draft.draft_number
                    and now.templates == self.templates)
        return True


@dataclass(frozen=True)
class Observation[T]:
    value: T
    evidence: ReadEvidence


def _sequences(draft):
    if draft.draft_id is None:
        return ()
    pk = draft.draft_id
    trigger, inspection, exemption = AssetPlanVersion.objects.values_list(
        "trigger_counter__pk", "inspection_counter__pk", "exemption_counter__pk").get(pk=pk)
    return (
        (pk, "trigger_counter", trigger, draft.config_number, draft.config_tail, (draft.review_id,)),
        (pk, "inspection_counter", inspection, draft.inspection_number, draft.inspection_tail, (draft.review_id,)),
        (pk, "exemption_counter", exemption, draft.exemption_number, draft.exemption_tail, ()),
    )


def coordinates(asset_id: UUID, number: int | None) -> SimulationCoordinates:
    draft = _coordinates(asset_id)
    counters, rows = chain_sources(asset_id)
    chain = _chain(counters, rows.defer("payload"))
    templates = ()
    if type(number) is int and 0 < number < 2**31:
        submitted = rows.filter(number=number, plan__asset_id=asset_id, asset_uuid=asset_id).first()
        if submitted:
            try:
                original = checked_snapshot(submitted)
            except ValidationError:
                pass  # No original template IDs can be trusted.
            else:
                templates = template_versions(original)
    return SimulationCoordinates(draft, _sequences(draft), chain, templates)


def checked_read[T](asset_id: UUID, *, number: int | None, read: Callable[[], T]) -> T:
    for _ in range(2):
        before = coordinates(asset_id, number)
        try:
            with collect() as evidence:
                observed = Observation(read(), evidence)
        except ValidationError as exc:
            if exc.code == "simulation_not_found" and (
                    not before.includes(evidence) or before != coordinates(asset_id, number)):
                continue
            raise
        after = coordinates(asset_id, number)
        if before == after and before.includes(observed.evidence) and before.matches(observed.value):
            return observed.value
    raise ValidationError("读取期间送审资料已变化，请刷新重试。", code="simulation_changed")


def consistent_read[T](asset_id: UUID, *, number: int | None, read: Callable[[], T]) -> T:
    postgres = connection.vendor == "postgresql"
    if postgres and (connection.in_atomic_block or not connection.get_autocommit()):
        return checked_read(asset_id, number=number, read=read)
    if connection.in_atomic_block:
        return read()
    with transaction.atomic():
        if postgres:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        return read()
