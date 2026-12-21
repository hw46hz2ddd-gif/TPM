"""Pin one inspection sequence, keeping maintenance evidence strictly separate."""

from dataclasses import replace
from uuid import UUID

from django.core.exceptions import ValidationError

from .asset_plan_history import AssetRef, PlanDraft, _require_asset, _require_version, _restore_with_items
from .checklist_catalog import ChecklistResponsible
from .inspection_rules import assess_inspection
from .models import ApplicabilityReview, AssetPlanVersion, InspectionBatch, InspectionEntry, PlanItem
from .trigger_history import _capture, _verify
from .trigger_results import Batch, TriggerHistory

Captured = tuple[ApplicabilityReview | None, int, list[int]]


def capture(version: AssetPlanVersion) -> Captured:
    return _capture(version, "inspection_counter__number", "inspection_batches__pk")


def verify(
    asset: AssetRef, version: AssetPlanVersion, captured: Captured, draft: PlanDraft | None, rows: list[PlanItem],
) -> TriggerHistory:
    history = _verify(asset, version, captured, draft, rows, InspectionBatch, InspectionEntry,
                      ChecklistResponsible.OPERATOR, assess_inspection)
    if not history.problem:
        return history

    # Only a continuous, unambiguous prefix within the independent counter is evidence.
    # Entry-level problems stay local: a later full save can stand on its own.
    review, head, _ = captured
    limit = head
    for start, _end in history.missing_ranges:
        limit = min(limit, start - 1)
    for batch in history.batches:
        if batch.problem or not review or batch.review_number > review.number:
            limit = min(limit, batch.number - 1)
    safe = tuple(b if b.number <= limit else Batch(None, problem=b.problem or history.problem)
                 for b in history.batches)
    missing = tuple((start, min(end, head)) for start, end in history.missing_ranges if start <= head)
    return replace(history, number=None, batches=safe, missing_ranges=missing)


def inspection_history(asset_id: UUID, *, draft_number: int | None = None) -> TriggerHistory:
    asset = _require_asset(asset_id)
    version = _require_version(asset, draft_number)
    captured = capture(version)
    try:
        draft, rows = _restore_with_items(asset, version)
    except ValidationError as exc:
        if getattr(exc, "code", None) != "plan_inconsistent":
            raise
        return TriggerHistory(version.number, None, (), (), "plan_inconsistent")
    return verify(asset, version, captured, draft, rows)
