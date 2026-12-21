"""Read the frozen submission even when its independent provenance check fails."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from django.core.exceptions import ValidationError

from . import applicability_history, exemption_history, inspection_history, trigger_history
from .applicability_results import summarize
from .asset_plan_history import AssetRef, _require_asset, _restore_with_items
from .asset_plan_readiness import _read_once
from .models import AssetPlanVersion, InspectionBatch, TriggerBatch
from .simulation_chain import SCOPE, RoundKey, checked_snapshot, key_for, read_chain
from .simulation_snapshot import Snapshot
from .template_reviews import _effective
from .trigger_rules import encode


@dataclass(frozen=True)
class RoundSummary:
    key: RoundKey
    draft_number: int
    review_number: int | None
    config_number: int | None
    inspection_number: int | None
    exemption_number: int | None
    submitted_by_id: int
    submitted_at: datetime
    external_count: int | None
    state: str
    actor_id: int | None
    decided_at: datetime | None
    note: str


@dataclass(frozen=True)
class ReviewHistory:
    entries: tuple[RoundSummary, ...]
    missing_ranges: tuple[tuple[int, int], ...]
    problems: tuple[tuple[int | None, str], ...]
    scope: str = SCOPE


@dataclass(frozen=True)
class CurrentComparison:
    asset: AssetRef
    draft_number: int | None
    review_number: int | None
    config_number: int | None
    inspection_number: int | None
    exemption_number: int | None
    templates: tuple[tuple[UUID, int, int | None], ...]
    state: str
    source_state: str


@dataclass(frozen=True)
class ReviewDetail:
    summary: RoundSummary
    snapshot: Snapshot | None
    current: CurrentComparison
    problems: tuple[tuple[int | None, str], ...]
    scope: str = SCOPE


def _problems(chain):
    issues = [(number, "simulation_inconsistent") for number in chain.disputed]
    if chain.problem:
        issues.append((None, chain.problem))
    return issues


def _summary(row, problems):
    try:
        snapshot = checked_snapshot(row)
    except ValidationError as exc:
        problems.append((row.number, exc.code))
        snapshot = None
    h = snapshot.header if snapshot else None
    decision = getattr(row, "decision", None)
    summary = RoundSummary(
        key_for(row), row.draft_number, h and h.review_number, h and h.config_number,
        h and h.inspection_number, h and h.exemption_number, row.submitted_by_id, row.submitted_at,
        len(snapshot.external) if snapshot else None, row.state,
        decision and decision.actor_id, decision and decision.decided_at, decision.note if decision else "",
    )
    return summary, snapshot


def history_once(asset_id: UUID) -> ReviewHistory:
    _require_asset(asset_id)
    chain = read_chain(asset_id)
    problems = _problems(chain)
    entries = tuple(_summary(row, problems)[0] for row in reversed(chain.entries))
    return ReviewHistory(entries, chain.missing_ranges, tuple(problems))


def _configs_match(module, model, context, number, tail, evidence):
    # Select only the submitted prefix. Later legitimate edits must not replace the cited entry.
    asset, version, review, draft, items = context
    ids = dict(model.objects.filter(version=version, number__lte=number).values_list("number", "pk"))
    if ids.get(number) != tail or len(ids) != number:
        return False
    history = module.verify(asset, version, (review, number, list(ids.values())), draft, items)
    if history.problem:
        return False
    latest = {}
    for batch in history.batches:
        for change in batch.changes:
            latest.setdefault(change.plan_item_id, (batch, change))
    for row in evidence:
        cfg = row.config
        if row.plan_item_id not in latest:
            return False
        batch, change = latest[row.plan_item_id]
        if (change.problem or cfg.number != batch.number or cfg.batch_id != ids[batch.number]
                or cfg.entry_id != change.entry_id or cfg.action != change.action
                or cfg.actor_id != batch.actor_id or cfg.created_at != batch.created_at
                or cfg.review_number != batch.review_number or cfg.change_reason != batch.change_reason
                or row.judgment.origin != change.origin or encode(dict(cfg.values)) != encode(dict(change.values))):
            return False
    return True


def _matches(version, snapshot):
    h = snapshot.header
    draft, items = _restore_with_items(h.asset, version)
    if (version.review_id != h.approval_id or version.catalog_id != h.catalog_id
            or draft.summary.round_no != h.round_no or version.reason != h.reason
            or version.created_at != h.created_at or version.created_by_id != h.created_by_id
            or len(items) != h.item_count):
        return False
    review = applicability_history.review_for(version, h.review_number)
    if review.pk != h.review_id:
        return False
    decisions = applicability_history.snapshot(version, review, items)
    for frozen, source, item in zip(snapshot.rows, draft.items, items, strict=True):
        current, old = decisions[item.pk], frozen.judgment
        if (item.pk != frozen.plan_item_id or item.template_item_id != frozen.template_item_id
                or source != frozen.source or current.pk != old.id or current.status != old.status
                or current.note != old.note or current.origin_id != old.origin_id or not current.origin
                or summarize(current.origin) != old.origin):
            return False
    context = h.asset, version, review, draft, items
    for role, module, model, number, tail in (
        ("maintenance", trigger_history, TriggerBatch, h.config_number, h.config_id),
        ("operator", inspection_history, InspectionBatch, h.inspection_number, h.inspection_id),
    ):
        evidence = [r for r in snapshot.rows if r.config and r.source.source.item.responsible == role]
        if not _configs_match(module, model, context, number, tail, evidence):
            return False
    if h.exemption_number:
        events = list(version.exemptions.filter(number__lte=h.exemption_number).select_related("review").order_by("number"))
        if not events or events[-1].pk != h.exemption_id:
            return False
        history = exemption_history.verify_chain(h.asset, version, (h.exemption_number, events), draft, items)
        record = history.entries[0].record
        if history.problem or not record:
            return False
        e = snapshot.exemption
        if e.state == "recorded":
            return (e.review_number == record.review_number and e.reason == record.reason
                    and e.reference == record.reference and e.action == record.action
                    and e.change_reason == record.change_reason and e.actor_id == record.actor_id
                    and e.created_at == record.created_at and e.excluded == tuple(i.plan_item_id for i in record.excluded))
    return True


def template_versions(snapshot):
    templates = []
    keys = dict.fromkeys((r.source.template_id, r.source.number) for r in snapshot.rows)
    for pk, original in keys:
        try:
            active = _effective(pk)
        except ValidationError:
            active = None
        templates.append((pk, original, active.version.number if active else None))
    return tuple(templates)


def _source_verified(version: AssetPlanVersion, snapshot: Snapshot) -> bool:
    try:
        return _matches(version, snapshot)
    except ValidationError:
        return False


def _current(asset_id, row, snapshot):
    report = _read_once(asset_id)
    source_state = "快照无法核实"
    if snapshot:
        valid = _source_verified(row.version, snapshot)
        source_state = "已核实" if valid else "当前来源无法核实"
    templates = template_versions(snapshot) if snapshot else ()
    return CurrentComparison(report.asset, report.draft_number, report.review_number, report.config_number,
                             report.inspection_number, report.exemption_number, templates,
                             report.state, source_state)


def detail_once(asset_id: UUID, *, number: int) -> ReviewDetail:
    _require_asset(asset_id)
    chain = read_chain(asset_id)
    if type(number) is int and 0 < number < 2**31:
        for row in chain.entries:
            if row.number == number:
                problems = _problems(chain)
                summary, snapshot = _summary(row, problems)
                current = _current(asset_id, row, snapshot)
                return ReviewDetail(summary, snapshot, current, tuple(problems))
    raise ValidationError("找不到该设备的可信送审轮次。", code="simulation_not_found")
