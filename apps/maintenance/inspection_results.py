"""Immutable operator-only views of a selected plan revision."""

from dataclasses import dataclass

from .asset_plan_history import AssetRef, PlanDraft
from .trigger_results import PreviousDraft, TriggerRow


@dataclass(frozen=True)
class InspectionResult:
    asset: AssetRef
    draft: PlanDraft | None = None
    review_number: int = 0
    number: int | None = 0
    blockers: tuple[str, ...] = ("draft_required",)
    items: tuple[TriggerRow, ...] = ()
    previous: PreviousDraft | None = None
