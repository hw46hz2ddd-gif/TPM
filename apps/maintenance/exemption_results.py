"""Immutable draft evidence, kept separate from plan approval and dispatch."""

from dataclasses import dataclass
from datetime import datetime

from .applicability_results import ReviewedItem
from .asset_plan_history import AssetRef, PlanDraft


@dataclass(frozen=True)
class Record:
    number: int
    review_number: int
    action: str
    actor_id: int
    created_at: datetime
    reason: str
    reference: str
    change_reason: str
    previous_number: int | None
    excluded: tuple[ReviewedItem, ...]


@dataclass(frozen=True)
class HistoryEntry:
    number: int
    record: Record | None
    problem: str = ""


@dataclass(frozen=True)
class ExemptionHistory:
    draft_number: int
    number: int
    entries: tuple[HistoryEntry, ...]
    missing_ranges: tuple[tuple[int, int], ...]
    problem: str = ""


@dataclass(frozen=True)
class PreviousDraft:
    draft_number: int
    state: str
    latest: Record | None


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
    current: Record | None = None
    latest: Record | None = None
    previous: PreviousDraft | None = None
    problem: str = ""

    @property
    def draft_number(self) -> int:
        return self.draft.summary.number if self.draft else 0

    @property
    def can_record(self) -> bool:
        return not self.blockers
