"""Immutable maintenance configuration views. No draft activates a plan."""

from dataclasses import dataclass

from .applicability_results import ReviewedItem
from .asset_plan_history import AssetRef, PlanDraft


@dataclass(frozen=True)
class TriggerRow:
    item: ReviewedItem
    state: str
    values: tuple[tuple[str, object], ...] = ()
    missing: tuple[str, ...] = ()
    external: tuple[str, ...] = ()


@dataclass(frozen=True)
class TriggerResult:
    asset: AssetRef
    draft: PlanDraft | None = None
    review_number: int = 0
    number: int = 0
    blockers: tuple[str, ...] = ("draft_required",)
    items: tuple[TriggerRow, ...] = ()
    operator: tuple[ReviewedItem, ...] = ()

    @property
    def draft_number(self):
        return self.draft.summary.number if self.draft else 0
