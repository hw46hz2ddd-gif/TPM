"""Pin one inspection sequence, keeping maintenance evidence strictly separate."""

from dataclasses import replace
from uuid import UUID

from django.core.exceptions import ValidationError

from .asset_plan_history import AssetRef, PlanDraft, _require_asset, _require_version, _restore_with_items
from .checklist_catalog import ChecklistResponsible
from .inspection_rules import assess_inspection
from .models import ApplicabilityReview, AssetPlanVersion, InspectionBatch, InspectionEntry, PlanItem
from .trigger_history import _capture, _verify
from .trigger_results import TriggerHistory

Captured = tuple[ApplicabilityReview | None, int, list[int]]


def capture(version: AssetPlanVersion) -> Captured:
    return _capture(version, "inspection_counter__number", "inspection_batches__pk")


def verify(
    asset: AssetRef, version: AssetPlanVersion, captured: Captured, draft: PlanDraft | None, rows: list[PlanItem],
) -> TriggerHistory:
    history = _verify(asset, version, captured, draft, rows, InspectionBatch, InspectionEntry,
                      ChecklistResponsible.OPERATOR, assess_inspection)
    return replace(history, number=None) if history.problem else history


def inspection_history(asset_id: UUID, *, draft_number: int | None = None) -> TriggerHistory:
    asset = _require_asset(asset_id)
    version = _require_version(asset, draft_number)
    captured = capture(version)
    try:
        draft, rows = _restore_with_items(asset, version)
    except ValidationError as exc:
        if getattr(exc, "code", None) != "plan_inconsistent":
            raise
        draft, rows = None, []
    return verify(asset, version, captured, draft, rows)
