"""Record review history internally. Real identity and authorization are outside this service."""

from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import transaction

from .catalog_history import (
    complete_decisions,
    inconsistent,
    latest_approval_id,
    lock_catalog_history,
    require_current,
    require_resolved,
    review_scope,
)
from .catalog_identity import RULE
from .catalog_versions import _check_actor, _required_text
from .models import CatalogAdjudication, CatalogDecision, CatalogReview, CatalogVersion
from .template_validation import CatalogIdentity, ReviewEvidence


def _conflict() -> ValidationError:
    return ValidationError("送审轮次或状态已变化，请重新核对。", code="review_conflict")


def _locked_version(version_id: UUID) -> CatalogVersion:
    lock_catalog_history()
    try:
        return CatalogVersion.objects.select_for_update().get(pk=version_id)
    except CatalogVersion.DoesNotExist:
        raise _conflict() from None


@transaction.atomic
def start_review(
    version_id: UUID, *, expected_last_round: int, actor: AbstractBaseUser, reference: str
) -> CatalogReview:
    _check_actor(actor)
    reference = _required_text(reference)
    if type(expected_last_round) is not int or expected_last_round < 0:
        raise ValidationError("上一轮编号必须是非负整数。", code="invalid_round")

    version = _locked_version(version_id)
    latest = version.reviews.order_by("-round_no").first()
    if latest is None:
        if expected_last_round != 0:
            raise _conflict()
    elif latest.status != CatalogReview.Status.REJECTED or latest.round_no != expected_last_round:
        raise _conflict()

    if CatalogAdjudication.objects.filter(
        review__version=version, outcome__in=["reused", "renumbered"]
    ).exists():
        raise ValidationError("已确认编号冲突，须更正源表并登记新版本。", code="correction_required")

    review = CatalogReview(version=version, round_no=expected_last_round + 1,
                           submitted_by=actor, reference=reference,
                           identity_rule=RULE, baseline_id=latest_approval_id())
    CatalogReview._writer.bulk_create([review])
    review_scope(review)
    return review


def _finish(review: CatalogReview, status: CatalogReview.Status) -> None:
    count = CatalogReview._writer.filter(pk=review.pk, status=CatalogReview.Status.PENDING).update(status=status)
    if count != 1:
        raise _conflict()
    # QuerySet.update does not refresh the review cached on the returned decision.
    review.status = status


@transaction.atomic
def record_decision(
    version_id: UUID, *, evidence: ReviewEvidence, actor: AbstractBaseUser, reason: str
) -> CatalogDecision:
    _check_actor(actor)
    if (
        not isinstance(evidence, ReviewEvidence)
        or evidence.stage not in CatalogDecision.Stage.values
        or type(evidence.round_no) is not int
        or evidence.round_no < 1
        or type(evidence.passed) is not bool
    ):
        raise ValidationError("请核对审批阶段、轮次和结论。", code="invalid_evidence")
    reference = _required_text(evidence.reference)
    reason = _required_text(reason)
    version = _locked_version(version_id)
    if evidence.identity != CatalogIdentity(version.sha256, version.parser_version):
        raise ValidationError("审批凭证与目录版本不符。", code="identity_mismatch")
    review = version.reviews.order_by("-round_no").first()
    if review is None or review.status != CatalogReview.Status.PENDING or review.round_no != evidence.round_no:
        raise _conflict()

    prior = list(review.decisions.all())
    required = [] if evidence.stage == CatalogDecision.Stage.ENGINEERING else [(CatalogDecision.Stage.ENGINEERING, True)]
    if [(d.stage, d.passed) for d in prior] != required:
        raise ValidationError("请先完成本轮工程复核，已经记录的决定不可重复提交。", code="stage_conflict")

    if evidence.passed:
        require_current(review)
        if not review.reference.strip() or any(not d.reason.strip() or not d.reference.strip() for d in prior):
            raise inconsistent()
        require_resolved(review)

    return _write_decision(review, evidence.stage, evidence.passed, actor, reference, reason)


def _write_decision(review: CatalogReview, stage: str, passed: bool, actor: AbstractBaseUser,
                    reference: str, reason: str) -> CatalogDecision:
    """The caller owns the history and version locks and has verified the stage."""
    decision = CatalogDecision(review=review, stage=stage, passed=passed,
                               actor=actor, reference=reference, reason=reason)
    CatalogDecision._writer.bulk_create([decision])
    if not passed:
        _finish(review, CatalogReview.Status.REJECTED)
    elif stage == CatalogDecision.Stage.BUSINESS:
        _finish(review, CatalogReview.Status.APPROVED)
    return decision


def approved_evidence(version_id: UUID) -> tuple[ReviewEvidence, ReviewEvidence] | None:
    """Return both simulated decisions from the latest round, never a grant of authority."""
    latest = (CatalogReview.objects.filter(version_id=version_id)
              .select_related("version").prefetch_related("decisions").order_by("-round_no").first())
    if latest is None or latest.status != CatalogReview.Status.APPROVED or not latest.reference.strip():
        return None

    try:
        decisions = complete_decisions(latest)
        if latest.identity_rule is not None:
            require_resolved(latest)
        elif latest.baseline_id is not None or latest.adjudications.exists():
            return None
    except ValidationError:
        return None

    identity = CatalogIdentity(latest.version.sha256, latest.version.parser_version)
    by_stage = {
        d.stage: ReviewEvidence(d.stage, identity, latest.round_no, d.passed, d.reference)
        for d in decisions.values()
    }
    return by_stage["engineering"], by_stage["business"]
