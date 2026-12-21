"""Validate the event sequence separately from each record's original evidence."""

from collections import defaultdict
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db.models import Q

from .applicability_history import _problem, _valid_header
from .applicability_results import ReviewedItem, Status, summarize
from .asset_plan_history import _require_asset, _require_version, _restore_with_items
from .checklist_catalog import ChecklistResponsible
from .exemption_results import ExemptionHistory, HistoryEntry, Record
from .models import ApplicabilityItem, AssetPlanVersion, ExemptionRecord
from .read_evidence import record_sequence

Action = ExemptionRecord.Action


def load_chain(asset, version):
    # Capture the counter and the exact immutable event IDs in one SELECT. A commit
    # between queries can add a new ID, but cannot change the captured sequence.
    pairs = list(AssetPlanVersion.objects.filter(pk=version.pk).values_list(
        "exemption_counter__number", "exemptions__pk", "exemption_counter__pk", "exemptions__number",
    ))
    record_sequence(version.pk, "exemption_counter", pairs)
    head = pairs[0][0] or 0
    ids = [pk for _, pk, *_ in pairs if pk is not None]
    moved = Q(asset_uuid=asset.id, draft_number=version.number) & ~Q(version=version)
    events = list(ExemptionRecord.objects.filter(Q(pk__in=ids) | moved)
                  .select_related("review").order_by("number", "pk"))
    return head, events


def _evidence(version, draft, rows, events):
    """Replay all maintenance submissions, including reviews with no exemption event."""
    selected = {row.pk: source for row, source in zip(rows, draft.items, strict=True)
                if source.source.item.responsible == ChecklistResponsible.MAINTENANCE}
    if not selected:
        return {event.review_id: () for event in events}
    grouped = defaultdict(dict)
    items = ApplicabilityItem.objects.filter(
        review__version=version, plan_item_id__in=selected,
    ).select_related("origin", "review").order_by("review__number")
    for item in items:
        grouped[item.review_id][item.plan_item_id] = item

    needed = {event.review_id for event in events if event.action != Action.WITHDRAW}
    latest = {}
    evidence = {}
    for review_id, entries in grouped.items():
        latest.update((pk, item) for pk, item in entries.items() if item.is_explicit)
        if review_id not in needed:
            continue
        review = next(iter(entries.values())).review
        problem = _problem(version, review, selected.keys(), entries, latest, require_explicit=False)
        if not problem and all(item.status == Status.EXCLUDED for item in entries.values()):
            evidence[review_id] = tuple(
                ReviewedItem(pk, source, Status.EXCLUDED, entries[pk].note, summarize(entries[pk].origin))
                for pk, source in selected.items()
            )
    return evidence


def _link_problem(asset, version, event, prior):
    if (event.version_id != version.pk or event.asset_uuid != asset.id
            or event.draft_number != version.number):
        return "记录与设备或稿号归属不符"
    if event.action not in Action.values or not 0 < event.number < 2**31:
        return "记录号或操作错误"
    if prior is None:
        if event.number != 1 or event.previous_id or event.action != Action.RECORD:
            return "首条记录或前序关系错误"
    elif (event.number != prior.number + 1 or event.previous_id != prior.pk
          or (event.action == Action.RECORD) != (prior.action == Action.WITHDRAW)
          or event.created_at < prior.created_at or event.review_number < prior.review_number):
        return "记录顺序、时间或操作关系错误"
    return ""


def _valid_text(value):
    return bool(value) and value == value.strip() and "\x00" not in value


def _record_problem(version, event, excluded):
    if event.created_at < version.created_at or not _valid_text(event.change_reason):
        return "记录时间或变更原因错误"
    if event.review_id:
        review = event.review
        if (review is None or review.version_id != version.pk or review.number != event.review_number
                or not 0 < review.number < 2**31 or not version.created_at <= review.created_at <= event.created_at):
            return "记录所指复核的归属、序号或时间错误"
        # Withdrawal attests to the target and the withdrawal itself, not the old review's rationale.
        if event.action != Action.WITHDRAW and not _valid_header(review, version):
            return "原复核保存信息不完整"
    elif event.review_number:
        return "缺少原复核"
    if event.action == Action.WITHDRAW:
        return "撤回不能填写新理由或引用" if event.reason or event.reference else ""
    if not _valid_text(event.reason) or not _valid_text(event.reference):
        return "缺少有效理由或引用"
    if excluded is None:
        return "无法核实记录时的维护排除依据"
    return ""


def basis(items):
    return tuple((item.plan_item_id, item.origin.number) for item in items)


def verify_chain(asset, version, chain, draft, rows):
    head, claims = chain
    # A foreign claim is evidence of a conflict, never a predecessor in this draft.
    events = [event for event in claims if event.version_id == version.pk]
    disputed = [HistoryEntry(event.number, None, "记录与设备或稿号归属不符")
                for event in claims if event.version_id != version.pk]
    evidence = _evidence(version, draft, rows, events) if draft and events else {}
    problem = disputed[0].problem if disputed else ""
    missing = []
    entries = []
    prior = None
    expected = 1
    for event in events:
        if event.number > expected:
            missing.append((expected, event.number - 1))
        expected = event.number + 1
        link = _link_problem(asset, version, event, prior)
        problem = problem or link
        excluded = evidence.get(event.review_id)
        issue = link or ("勾选稿无法核实" if draft is None else _record_problem(version, event, excluded))
        if not issue and prior and entries[-1].record and event.action in (Action.CORRECT, Action.RECONFIRM):
            changed = basis(entries[-1].record.excluded) != basis(excluded)
            if changed != (event.action == Action.RECONFIRM):
                # Both bases are verifiable, so this is a contradictory transition, not missing evidence.
                issue = "操作与维护依据变化不符"
                problem = problem or issue
        record = None
        if not issue:
            record = Record(event.number, event.review_number, event.action, event.actor_id, event.created_at,
                            event.reason, event.reference, event.change_reason, prior.number if prior else None,
                            () if event.action == Action.WITHDRAW else excluded)
        entries.append(HistoryEntry(event.number, record, issue))
        prior = event
    if expected <= head:
        missing.append((expected, head))
    if head != len(events) or expected != head + 1 or missing:
        problem = problem or "独立序号与现有记录不一致"
    entries.extend(disputed)
    entries.sort(key=lambda entry: entry.number, reverse=True)
    return ExemptionHistory(version.number, head, tuple(entries), tuple(reversed(missing)), problem)


def exemption_history(asset_id: UUID, *, draft_number: int | None = None) -> ExemptionHistory:
    asset = _require_asset(asset_id)
    version = _require_version(asset, draft_number)
    chain = load_chain(asset, version)
    try:
        draft, rows = _restore_with_items(asset, version)
    except ValidationError:
        draft, rows = None, ()
    return verify_chain(asset, version, chain, draft, rows)


def read_exemption_record(asset_id: UUID, *, number: int, draft_number: int | None = None) -> Record:
    history = exemption_history(asset_id, draft_number=draft_number)
    if type(number) is int and 0 < number < 2**31:
        matches = [e for e in history.entries if e.number == number]
        if matches:
            verified = [entry.record for entry in matches if entry.record]
            if len(verified) == 1:
                return verified[0]
            raise ValidationError("第 %(draft_number)s 稿第 %(number)s 条记录无法核实。",
                                  code="exemption_inconsistent",
                                  params={"draft_number": history.draft_number, "number": number})
    raise ValidationError("找不到指定豁免记录。", code="exemption_not_found")
