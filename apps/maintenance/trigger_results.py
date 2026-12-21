"""Immutable maintenance configuration views. No draft activates a plan."""

from dataclasses import dataclass
from datetime import datetime

from .applicability_results import ReviewedItem, ReviewSummary
from .asset_plan_history import AssetRef, PlanDraft


@dataclass(frozen=True)
class Change:
    plan_item_id: int
    number: int
    entry_id: int
    action: str
    actor_id: int | None = None
    origin: ReviewSummary | None = None
    values: tuple = ()
    before: tuple = ()
    problem: str = ""


@dataclass(frozen=True)
class Batch:
    number: int | None
    review_number: int | None = None
    actor_id: int | None = None
    created_at: datetime | None = None
    change_reason: str = ""
    changes: tuple[Change, ...] = ()
    problem: str = ""


@dataclass(frozen=True)
class TriggerHistory:
    draft_number: int
    number: int | None
    batches: tuple[Batch, ...]
    missing_ranges: tuple[tuple[int, int], ...]
    problem: str


@dataclass(frozen=True)
class TriggerRow:
    item: ReviewedItem
    state: str
    values: tuple[tuple[str, object], ...] = ()
    missing: tuple[str, ...] = ()
    external: tuple[str, ...] = ()
    last: Change | None = None
    problem: str = ""


@dataclass(frozen=True)
class PreviousMatch:
    plan_item_id: int
    row: TriggerRow
    changes: tuple[str, ...]


@dataclass(frozen=True)
class PreviousDraft:
    draft_number: int
    state: str
    number: int | None = None
    matches: tuple[PreviousMatch, ...] = ()


@dataclass(frozen=True)
class TriggerResult:
    asset: AssetRef
    draft: PlanDraft | None = None
    review_number: int = 0
    number: int = 0
    blockers: tuple[str, ...] = ("draft_required",)
    items: tuple[TriggerRow, ...] = ()
    operator: tuple[ReviewedItem, ...] = ()
    previous: PreviousDraft | None = None

    @property
    def draft_number(self):
        return self.draft.summary.number if self.draft else 0
