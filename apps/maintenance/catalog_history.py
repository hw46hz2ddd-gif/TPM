"""Build a review's evidence from immutable rows up to its approval boundary."""

import json
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.db import connection
from django.db.models import Exists, OuterRef, Q, Subquery

from .catalog_comparison import load_snapshots
from .catalog_identity import RULE, IdentityCase, Snapshot, cases_from_history, identity_cases
from .models import CatalogDecision, CatalogReview


@dataclass(frozen=True)
class ReviewScope:
    cases: tuple[IdentityCase, ...]
    last_seen: Snapshot
    current: Snapshot


def lock_catalog_history() -> None:
    # A version row cannot serialize two different candidates for the first approval.
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(1414548736, 12)")


def inconsistent() -> ValidationError:
    return ValidationError("目录批准历史或复核依据不完整。", code="catalog_inconsistent")


def _approvals():
    # Keep the decision's position even when a stored approval disagrees with its result.
    business = CatalogDecision.objects.filter(review_id=OuterRef("pk"), stage=CatalogDecision.Stage.BUSINESS)
    later = CatalogReview.objects.filter(version_id=OuterRef("version_id"), round_no__gt=OuterRef("round_no"))
    return (CatalogReview.objects.annotate(approval_id=Subquery(business.values("pk")), superseded=Exists(later))
            .filter(Q(status=CatalogReview.Status.APPROVED) | Exists(business.filter(passed=True))))


def latest_approval_id() -> int | None:
    # A corrupted terminal row must never look like an empty history.
    approvals = _approvals()
    if approvals.filter(approval_id__isnull=True).exists():
        raise inconsistent()
    return approvals.order_by("-approval_id").values_list("approval_id", flat=True).first()


def complete_decisions(review: CatalogReview) -> dict[str, CatalogDecision]:
    decisions = {d.stage: d for d in review.decisions.all()}
    if (review.status != CatalogReview.Status.APPROVED or not review.reference.strip()
            or decisions.keys() != set(CatalogDecision.Stage.values)
            or any(not d.passed or not d.reason.strip() or not d.reference.strip() for d in decisions.values())
            or decisions["engineering"].pk >= decisions["business"].pk):
        raise inconsistent()
    return decisions


def require_current(review: CatalogReview) -> None:
    if review.identity_rule is None:
        raise ValidationError("旧待审轮次须先驳回再按当前规则重送。", code="legacy_review")
    if review.identity_rule != RULE:
        raise inconsistent()
    if review.baseline_id != latest_approval_id():
        raise ValidationError("其他版本已获批准，请驳回后按新历史重送。", code="baseline_changed")


def _check_findings(review: CatalogReview, cases: tuple[IdentityCase, ...]) -> None:
    remaining = {case.key: case for case in cases}
    for row in review.adjudications.all():
        case = remaining.pop(row.case_key, None)
        if (case is None or row.kind != case.kind or row.pairs != []
                or row.outcome != ("same_task" if case.kind == "same_id" else "independent")
                or not row.reason.strip() or not row.reference.strip()
                or json.dumps(row.sources, sort_keys=True) != json.dumps(case.sources, sort_keys=True)):
            raise inconsistent()
    if remaining:
        if review.status == CatalogReview.Status.APPROVED:
            raise inconsistent()
        raise ValidationError("尚有编号事项未完成工程裁定。", code="identity_unresolved")


def review_scope(review: CatalogReview) -> ReviewScope:
    """Replay approved catalogs once in business-decision order, excluding later approvals."""
    if review.identity_rule != RULE:
        raise inconsistent()
    # Even a round with no cases must be tied to the actual preceding approval.
    if review.status == CatalogReview.Status.APPROVED:
        business = complete_decisions(review)["business"]
        predecessor = (_approvals().filter(approval_id__lt=business.pk)
                       .order_by("-approval_id").values_list("approval_id", flat=True).first())
        if predecessor != review.baseline_id:
            raise inconsistent()
    prior = []
    if review.baseline_id is not None:
        # Legacy approvals predate all rule-1 submissions. Their decision may be absent
        # in a damaged database, so a numeric cutoff alone could hide them from replay.
        in_scope = Q(approval_id__lte=review.baseline_id) | Q(identity_rule__isnull=True, approval_id__isnull=True)
        prior = list(_approvals().filter(in_scope)
                     .order_by("approval_id").prefetch_related("decisions", "adjudications"))
    snapshots = load_snapshots({review.version_id, *(r.version_id for r in prior)})
    last_seen = {}
    previous = {}
    boundary = None
    for approved in prior:
        if approved.superseded or approved.version_id == review.version_id:
            raise inconsistent()
        complete_decisions(approved)
        rows = snapshots[approved.version_id]
        if approved.identity_rule is not None:
            if approved.identity_rule != RULE or approved.baseline_id != boundary:
                raise inconsistent()
            cases = cases_from_history(approved.pk, last_seen, previous, rows)
            _check_findings(approved, cases)
        elif approved.baseline_id is not None or approved.adjudications.all():
            raise inconsistent()
        last_seen.update(rows)
        previous = rows
        boundary = approved.approval_id
    if boundary != review.baseline_id:
        raise inconsistent()
    current = snapshots[review.version_id]
    history = tuple(snapshots[r.version_id] for r in prior)
    return ReviewScope(identity_cases(review.pk, history, current), last_seen, current)


def check_review_id(review_id: int) -> None:
    if type(review_id) is not int or not 0 < review_id < 2**63:
        raise ValidationError("请提供有效的送审记录编号。", code="review_conflict")


def review_cases(review_id: int) -> tuple[IdentityCase, ...]:
    check_review_id(review_id)
    try:
        review = CatalogReview.objects.get(pk=review_id)
    except CatalogReview.DoesNotExist:
        raise ValidationError("找不到送审轮次。", code="review_conflict") from None
    return review_scope(review).cases


def require_resolved(review: CatalogReview) -> None:
    _check_findings(review, review_scope(review).cases)
