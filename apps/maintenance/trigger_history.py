"""Capture one configuration sequence, then verify only the evidence each change used."""

from collections import defaultdict
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db.models import Q, Subquery

from .applicability_history import _problem, _reviews
from .applicability_results import ReviewedItem, Status, summarize
from .asset_plan_history import _require_asset, _require_version, _restore_with_items
from .checklist_catalog import ChecklistResponsible
from .models import ApplicabilityItem, AssetPlanVersion, TriggerBatch, TriggerEntry
from .read_evidence import record_sequence
from .trigger_results import Batch, Change, TriggerHistory
from .trigger_rules import assess, decode, encode


def capture(version):
    return _capture(version, "trigger_counter", "trigger_batches")


def _capture(version, counter, batches):
    # Pin the review and batch IDs with the independent counter in the same statement.
    reviews = _reviews(version)
    rows = list(AssetPlanVersion.objects.filter(pk=version.pk).annotate(
        latest=Subquery(reviews.values("pk")[:1]),
    ).values_list(f"{counter}__number", f"{batches}__pk", f"{counter}__pk", f"{batches}__number", "latest"))
    record_sequence(version.pk, counter, rows)
    head, _, _, _, review_id = rows[0]
    review = reviews.get(pk=review_id) if review_id else None
    return review, head or 0, [pk for _, pk, *_ in rows if pk is not None]


def _decisions(version, rows, needed):
    """A damaged historical row cannot invalidate another row's explicit decision."""
    latest, checked = {}, {}
    entries = ApplicabilityItem.objects.filter(
        review__version=version, plan_item_id__in=rows,
    ).select_related("origin", "review").order_by("review__number")
    for entry in entries:
        pk = entry.plan_item_id
        if entry.is_explicit:
            latest[pk] = entry
        if entry.review_id not in needed:
            continue
        if not _problem(version, entry.review, {pk}, {pk: entry}, latest, require_explicit=False):
            checked[entry.review_id, pk] = entry
    return checked


def historical_items(version, draft, rows, review):
    checked = _decisions(version, [r.pk for r in rows], {review.pk})
    for row, source in zip(rows, draft.items, strict=True):
        decision = checked.get((review.pk, row.pk))
        if decision is None:
            yield ReviewedItem(row.pk, source, "unverified", "", None)
        else:
            origin = summarize(decision.origin) if decision.origin_id else None
            yield ReviewedItem(row.pk, source, decision.status, decision.note, origin)


def _change(batch, entry, prior, decision, cadence, assess_values):
    pk = entry.plan_item_id
    identity = (pk, batch.number, entry.pk, entry.action)
    if not decision or decision.status != Status.APPLICABLE or decision.origin_id != entry.origin_id:
        return Change(*identity, problem="原适用判断无法核实")
    try:
        values = decode(entry.parameters)
        result = assess_values(cadence, values)
        if entry.action == "clear":
            if values:
                return Change(*identity, problem="清空操作含参数")
        elif result.values == assess_values(cadence, {}).values or encode(dict(result.values)) != entry.parameters:
            return Change(*identity, problem="配置参数不完整或不规范")
    except ValidationError:
        return Change(*identity, problem="配置参数无法核实")
    before = prior.values if prior and prior.entry_id == entry.previous_id and not prior.problem else ()
    return Change(*identity, batch.actor_id, summarize(decision.origin), tuple(sorted(values.items())), before)


def _structure(asset, version, batch, entries, selected, prior, last):
    if (batch.version_id != version.pk or batch.asset_uuid != asset.id or batch.draft_number != version.number
            or batch.review.version_id != version.pk or batch.review.number != batch.review_number):
        return "配置批次归属错误"
    if (not 0 < batch.number < 2**31 or not 0 < batch.review_number < 2**31
            or not batch.change_reason or batch.change_reason.strip() != batch.change_reason
            or "\x00" in batch.change_reason or not version.created_at <= batch.review.created_at <= batch.created_at
            or (prior and (batch.created_at < prior.created_at or batch.review_number < prior.review_number))):
        return "配置批次编号、原因或时间错误"
    if not entries or len(entries) != batch.item_count:
        return "批次明细数量不符"
    for entry in entries:
        if entry.judgment.plan_item_id != entry.plan_item_id or entry.judgment.review_id != batch.review_id:
            return "变更明细与固定复核行归属不符"
        previous = last.get(entry.plan_item_id)
        if entry.plan_item_id not in selected or entry.previous_id != (previous.pk if previous else None):
            return "明细归属或前条关系错误"
        if entry.action not in ("clear", "save", "reconfirm"):
            return "操作类型错误"
        if not previous or previous.action == "clear":
            if entry.action != "save":
                return "无旧值可供操作"
        elif entry.action != "clear" and (entry.action == "reconfirm") != (entry.origin_id != previous.origin_id):
            return "明细操作与原判断变化不一致"
    return ""


def verify(asset, version, captured, draft, rows):
    return _verify(asset, version, captured, draft, rows, TriggerBatch, TriggerEntry,
                   ChecklistResponsible.MAINTENANCE, assess)


def _verify(asset, version, captured, draft, rows, batch_model, entry_model, responsible, assess_values):
    review, head, ids = captured
    # Also check claims filed under a foreign draft, never treating them as local predecessors.
    moved = ~Q(version=version) & (Q(asset_uuid=asset.id, draft_number=version.number)
                                   | Q(entries__plan_item__version=version))
    claims = list(batch_model.objects.filter(Q(pk__in=ids) | moved).select_related("review")
                  .distinct().order_by("number", "pk"))
    grouped = defaultdict(list)
    for entry in entry_model.objects.filter(batch_id__in=ids).select_related("judgment").order_by("pk"):
        grouped[entry.batch_id].append(entry)
    selected = {row.pk: source.source.item.cadence for row, source in zip(rows, draft.items if draft else (), strict=True)
                if source.source.item.responsible == responsible}
    needed = {batch.review_id for batch in claims}
    evidence = _decisions(version, selected, needed) if needed and selected else {}
    batches, missing = [], []
    problem = ""
    last, changes = {}, {}
    prior = None
    expected = 1
    for batch in claims:
        if batch.version_id != version.pk:
            problem = "配置批次归属有争议"
            batches.append(Batch(batch.number, problem=problem))
            continue
        if batch.number > expected:
            missing.append((expected, batch.number - 1))
        expected = batch.number + 1
        entries = grouped[batch.pk]
        issue = _structure(asset, version, batch, entries, selected, prior, last)
        if issue:
            problem = problem or issue
            batches.append(Batch(batch.number, problem=issue))
        else:
            records = []
            for entry in entries:
                pk = entry.plan_item_id
                decision = evidence.get((batch.review_id, pk))
                change = _change(batch, entry, changes.get(pk), decision, selected[pk], assess_values)
                changes[pk] = change
                records.append(change)
            batches.append(Batch(batch.number, batch.review_number, batch.actor_id, batch.created_at,
                                 batch.change_reason, tuple(records)))
        last.update((entry.plan_item_id, entry) for entry in entries)
        prior = batch
    if expected <= head:
        missing.append((expected, head))
    if missing or head != len(ids) or expected != head + 1 or (prior and (not review or prior.review_number > review.number)):
        problem = problem or "配置序号或复核号不一致"
    return TriggerHistory(version.number, head, tuple(reversed(batches)), tuple(reversed(missing)), problem)


def trigger_history(asset_id: UUID, *, draft_number: int | None = None) -> TriggerHistory:
    asset = _require_asset(asset_id)
    version = _require_version(asset, draft_number)
    captured = capture(version)
    try:
        draft, rows = _restore_with_items(asset, version)
    except ValidationError:
        draft, rows = None, ()
    return verify(asset, version, captured, draft, rows)
