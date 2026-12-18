"""Immutable draft evidence, kept separate from plan approval and dispatch."""

from dataclasses import dataclass

from .applicability_results import ReviewedItem
from .asset_plan_history import AssetRef, PlanDraft


@dataclass(frozen=True)
class ExemptionResult:
    asset: AssetRef
    draft: PlanDraft | None = None
    review_number: int = 0
    number: int = 0
    blockers: tuple[str, ...] = ("draft_required",)
    applicable: tuple[ReviewedItem, ...] = ()
    pending: tuple[ReviewedItem, ...] = ()
    excluded: tuple[ReviewedItem, ...] = ()
    operator_pending: tuple[ReviewedItem, ...] = ()
    state: str = "unrecorded"
    current: None = None

    @property
    def draft_number(self) -> int:
        return self.draft.summary.number if self.draft else 0

    @property
    def can_record(self) -> bool:
        return not self.blockers
