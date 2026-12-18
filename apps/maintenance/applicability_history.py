"""Locate exact per-draft reviews without substituting a different revision."""

from dataclasses import replace
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db.models import Count, Exists, F, OuterRef, Q, Window
from django.db.models.functions import RowNumber

from .applicability_results import (
    ApplicabilityResult, HistoryEntry, PreviousDraft, PreviousMatch, ReviewHistory, Status, UnverifiedSummary,
    result_for, summarize,
)
from .asset_plan_history import _require_asset, _require_version, _restore_with_items
from .models import ApplicabilityItem, ApplicabilityReview, AssetPlanVersion


def _reviews(version):
    # A misplaced header must not make the prior judgment current again. Only a complete
    # set of this draft's unique items can claim a header filed under a different draft.
    claims = (ApplicabilityItem.objects.filter(plan_item__version=version, review__item_count=version.item_count)
              .values("review_id").annotate(total=Count("pk")).filter(total=version.item_count)
              .values("review_id"))
    foreign = ApplicabilityItem.objects.filter(review_id=OuterRef("pk")).exclude(plan_item__version=version)
    # A stray item can also be a full set for a one-item draft. At the same number,
    # verify this draft's own unique header first and keep the other claim as a diagnostic.
    return ApplicabilityReview.objects.annotate(has_foreign_items=Exists(foreign), local_header=Q(version=version)).filter(
        Q(version=version) | Q(pk__in=claims, has_foreign_items=False)
    ).order_by("-number", "-local_header", "pk")


def review_for(version: AssetPlanVersion, number: int | None = None) -> ApplicabilityReview | None:
    reviews = _reviews(version)
    if number is None:
        return reviews.first()
    if type(number) is int and 0 < number < 2**31:
        review = reviews.filter(number=number).first()
        if review:
            return review
    raise ValidationError("找不到指定复核。", code="review_not_found")


def _valid_header(review, version):
    return (review.version_id == version.pk and 0 < review.number < 2**31
            and review.created_at >= version.created_at and review.item_count == version.item_count
            and review.reason and review.reason == review.reason.strip() and "\x00" not in review.reason)


def _problem(version, review, ids, entries, latest, *, require_explicit=True):
    if not _valid_header(review, version):
        return "复核保存信息不完整"
    if entries.keys() != ids:
        return "明细数量或勾选稿归属错误"
    explicit = False
    for pk, entry in entries.items():
        if (entry.status not in Status.values or entry.note != entry.note.strip() or "\x00" in entry.note
                or (entry.status != Status.PENDING and not entry.note)):
            return "判断状态或逐项说明不完整"
        origin = entry.origin
        original = latest.get(pk)
        if (entry.is_explicit != (entry.origin_id == review.pk)
                or entry.origin_id != (original.review_id if original else None)):
            return "来源与本稿最近一次明确提交的判断不一致"
        if origin is None:
            if entry.status != Status.PENDING or entry.note:
                return "没有原判断的项目只能是空白待确认项"
            continue
        if origin.pk == review.pk:
            explicit = True
            continue
        # Only the original decision on this row matters. An unrelated row may be damaged.
        if (not _valid_header(origin, version) or origin.number >= review.number
                or origin.created_at > review.created_at
                or original.origin_id != origin.pk
                or (original.status, original.note) != (entry.status, entry.note)):
            return "原判断缺失、归属错误或内容不一致"
    return "" if explicit or not require_explicit else "本次没有明确提交的项目"


def snapshot(version, review, rows) -> dict[int, ApplicabilityItem]:
    if review is None:
        return {}
    entries = {i.plan_item_id: i for i in review.items.select_related("origin")}
    ids = {row.pk for row in rows}
    # Check the most recent submission as of the requested review, even after a reaffirmation.
    submissions = ApplicabilityItem.objects.filter(
        review__version=version, review__number__lte=review.number, plan_item_id__in=ids, is_explicit=True,
    ).annotate(position=Window(
        RowNumber(), partition_by=F("plan_item_id"), order_by=F("review__number").desc(),
    )).filter(position=1)
    latest = {item.plan_item_id: item for item in submissions}
    problem = _problem(version, review, ids, entries, latest)
    if problem:
        raise ValidationError(
            "第 %(draft_number)s 稿第 %(review_number)s 次复核无法核实，%(reason)s。",
            code="review_inconsistent",
            params={"draft_number": version.number, "review_number": review.number, "reason": problem},
        )
    return entries


def _history_entry(review, version, problem):
    if review.version_id != version.pk or review.has_foreign_items:
        return HistoryEntry(UnverifiedSummary(review.number), "复核与勾选稿归属不符")
    return HistoryEntry(summarize(review), problem)


def applicability_history(asset_id: UUID, *, draft_number: int | None = None) -> ReviewHistory:
    asset = _require_asset(asset_id)
    version = _require_version(asset, draft_number)
    reviews = list(_reviews(version))
    missing = []
    for newer, older in zip(reviews, [*reviews[1:], None]):
        start = older.number + 1 if older else 1
        if start < newer.number:
            missing.append((start, newer.number - 1))
    try:
        _, rows = _restore_with_items(asset, version)
    except ValidationError:
        records = tuple(_history_entry(r, version, "勾选稿无法核实") for r in reviews)
        return ReviewHistory(version.number, records, tuple(missing))

    ids = {row.pk for row in rows}
    grouped = {r.pk: {} for r in reviews}
    for entry in ApplicabilityItem.objects.filter(review_id__in=grouped).select_related("origin"):
        grouped[entry.review_id][entry.plan_item_id] = entry

    # Walk once in review order so a later decision cannot change an earlier diagnostic.
    latest = {}
    records = []
    for review in reversed(reviews):
        entries = grouped[review.pk]
        if review.local_header:
            latest.update((pk, item) for pk, item in entries.items() if item.is_explicit)
        problem = _problem(version, review, ids, entries, latest)
        records.append(_history_entry(review, version, problem))
    return ReviewHistory(version.number, tuple(reversed(records)), tuple(missing))


def _changed_fields(old, new):
    for field, before, after in (
        ("template", old.template_id, new.template_id),
        ("version", old.number, new.number),
        ("catalog", old.source.version.id, new.source.version.id),
        ("responsibility", old.source.item.responsible, new.source.item.responsible),
    ):
        if before != after:
            yield field


def with_previous(result: ApplicabilityResult, rows) -> ApplicabilityResult:
    """Compare just the adjacent draft. Never use its judgment as a default."""
    number = result.draft.summary.number - 1
    if not number:
        return result
    asset = result.draft.asset
    review = None
    try:
        previous = _require_version(asset, number)
        review = review_for(previous)
        draft, old_rows = _restore_with_items(asset, previous)
        decisions = snapshot(previous, review, old_rows)
    except ValidationError as exc:
        reference = PreviousDraft(number, review.number if review else None, "unavailable", reason=exc.messages[0])
        return replace(result, previous=reference)
    if review is None:
        return replace(result, previous=PreviousDraft(number, 0, "unreviewed"))
    old = result_for(draft, old_rows, review, decisions)
    by_task = {row.task_id: item for row, item in zip(old_rows, old.items, strict=True)}
    matches = []
    for row, current in zip(rows, result.items, strict=True):
        prior = by_task.get(row.task_id)
        if prior:
            changes = tuple(_changed_fields(prior.source, current.source))
            matches.append(PreviousMatch(row.pk, prior, changes))
    return replace(result, previous=PreviousDraft(number, review.number, "reviewed", tuple(matches)))
