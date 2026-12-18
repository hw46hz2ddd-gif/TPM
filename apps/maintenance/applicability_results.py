"""Immutable applicability views and diagnostics. Nothing in a review activates a plan."""

from dataclasses import dataclass
from datetime import datetime

from .asset_plan_history import PlanDraft
from .checklist_catalog import ChecklistCadence, ChecklistResponsible
from .models import ApplicabilityItem, ApplicabilityReview, PlanItem
from .selection_comparison import SelectionSource

Status = ApplicabilityItem.Status


@dataclass(frozen=True)
class Judgment:
    plan_item_id: int
    status: str
    note: str = ""


@dataclass(frozen=True)
class ReviewSummary:
    number: int
    actor_id: int
    created_at: datetime
    reason: str
    item_count: int


def summarize(review: ApplicabilityReview) -> ReviewSummary:
    return ReviewSummary(review.number, review.actor_id, review.created_at, review.reason, review.item_count)


@dataclass(frozen=True)
class ReviewedItem:
    plan_item_id: int
    source: SelectionSource
    status: str
    note: str
    origin: ReviewSummary | None


@dataclass(frozen=True)
class Counts:
    pending: int
    applicable: int
    excluded: int


@dataclass(frozen=True)
class PreviousMatch:
    plan_item_id: int
    item: ReviewedItem
    changes: tuple[str, ...]


@dataclass(frozen=True)
class PreviousDraft:
    draft_number: int
    review_number: int | None
    state: str
    matches: tuple[PreviousMatch, ...] = ()
    reason: str = ""


@dataclass(frozen=True)
class UnverifiedSummary:
    """Only the number is safe to display when a review's ownership is disputed."""

    number: int
    actor_id: None = None
    created_at: None = None
    reason: None = None
    item_count: None = None


@dataclass(frozen=True)
class HistoryEntry:
    summary: ReviewSummary | UnverifiedSummary
    problem: str = ""

    @property
    def damaged(self) -> bool:
        return bool(self.problem)


@dataclass(frozen=True)
class ReviewHistory:
    draft_number: int
    reviews: tuple[HistoryEntry, ...]
    missing_ranges: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class ApplicabilityResult:
    draft: PlanDraft
    summary: ReviewSummary | None
    items: tuple[ReviewedItem, ...]
    operator: Counts
    maintenance: Counts
    pending: tuple[ReviewedItem, ...]
    cadence_required: tuple[ReviewedItem, ...]
    warnings: tuple[str, ...]
    previous: PreviousDraft | None = None

    @property
    def number(self) -> int:
        return self.summary.number if self.summary else 0


def _counts(items, role):
    states = [item.status for item in items if item.source.source.item.responsible == role]
    return Counts(states.count(Status.PENDING), states.count(Status.APPLICABLE), states.count(Status.EXCLUDED))


def result_for(
    draft: PlanDraft, rows: list[PlanItem], review: ApplicabilityReview | None,
    decisions: dict[int, ApplicabilityItem],
) -> ApplicabilityResult:
    items = []
    for row, source in zip(rows, draft.items, strict=True):
        if review is None:
            items.append(ReviewedItem(row.pk, source, Status.PENDING, "", None))
        else:
            decision = decisions[row.pk]
            origin = summarize(decision.origin) if decision.origin_id else None
            items.append(ReviewedItem(row.pk, source, decision.status, decision.note, origin))
    operator = _counts(items, ChecklistResponsible.OPERATOR)
    maintenance = _counts(items, ChecklistResponsible.MAINTENANCE)
    pending = tuple(i for i in items if i.status == Status.PENDING)
    other = tuple(i for i in items if i.status == Status.APPLICABLE
                  and i.source.source.item.cadence == ChecklistCadence.OTHER)
    warnings = []
    if not maintenance.applicable:
        warnings.append("maintenance_pending" if maintenance.pending else "maintenance_plan_or_exemption_required")
    if other:
        warnings.append("cadence_required")
    return ApplicabilityResult(draft, summarize(review) if review else None, tuple(items), operator,
                               maintenance, pending, other, tuple(warnings))
