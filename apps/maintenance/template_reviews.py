"""Internal template review records. No production identity or authorization checks."""

from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from .catalog_versions import _check_actor, _required_text
from .models import MaintenanceTemplate, TemplateDecision, TemplateReview, TemplateVersion
from .template_versions import (
    TemplateSnapshot, _append, _conflict, _inconsistent, _locked_version, _not_found, _require_draft, read_template,
)

Status = TemplateReview.Status


def _text(value: str) -> str:
    value = _required_text(value)
    if "\x00" in value:
        raise ValidationError("文本中不能包含空字符。", code="required")
    return value


def _reviews():
    return TemplateReview.objects.select_related("version", "baseline", "decision")


def _lock_actor(actor: AbstractBaseUser) -> None:
    # A saved instance can outlive its row. Lock after the template and keep
    # the account from disappearing until the evidence has been written.
    users = get_user_model().objects.select_for_update(no_key=True)
    if not users.filter(pk=actor.pk).exists():
        raise ValidationError("请提供已保存的操作人账号。", code="invalid_actor")


def _check_ownership(review: TemplateReview) -> None:
    if review.version.template_id != review.template_id:
        raise _inconsistent()
    if review.baseline_id is not None and review.baseline.template_id != review.template_id:
        raise _inconsistent()


def _check_facts(review: TemplateReview) -> None:
    _check_ownership(review)
    # A rejected submission preserves the original defect for inspection.
    # Its rejection still needs complete, independent decision evidence.
    if review.status != Status.REJECTED:
        if not review.reference.strip():
            raise _inconsistent()
        if review.baseline_id is not None and review.baseline.number >= review.version.number:
            raise _inconsistent()
    decision = getattr(review, "decision", None)
    if review.status == Status.PENDING:
        if decision is not None:
            raise _inconsistent()
        return
    approved = review.status in (Status.EFFECTIVE, Status.SUPERSEDED)
    if (
        review.status not in Status.values or decision is None or decision.passed != approved
        or not decision.reason.strip() or not decision.reference.strip()
    ):
        raise _inconsistent()


def _approvals(template_id: UUID):
    # Include contradictory rows so a damaged approval cannot disappear from history.
    return _reviews().filter(
        Q(template_id=template_id) | Q(version__template_id=template_id),
        Q(status__in=[Status.EFFECTIVE, Status.SUPERSEDED]) | Q(decision__passed=True),
    )


def _check_record(review: TemplateReview) -> None:
    _check_facts(review)
    if review.status not in (Status.EFFECTIVE, Status.SUPERSEDED):
        return

    # Each approval must point to the immediately preceding approval. Drafts
    # and rejections may leave gaps in the version numbers.
    earlier = _approvals(review.template_id).filter(version__number__lt=review.version.number)
    previous_id = None
    for prior in earlier.order_by("version__number"):
        _check_facts(prior)
        if prior.status != Status.SUPERSEDED or prior.baseline_id != previous_id:
            raise _inconsistent()
        previous_id = prior.version_id
    if review.baseline_id != previous_id:
        raise _inconsistent()


def _effective(template_id: UUID) -> TemplateReview | None:
    current = _approvals(template_id).order_by("-version__number").first()
    if current is not None:
        _check_record(current)
        if current.status != Status.EFFECTIVE:
            raise _inconsistent()
    return current


@transaction.atomic
def submit_template(
    template_id: UUID, *, number: int, actor: AbstractBaseUser, reference: str
) -> TemplateReview:
    _check_actor(actor)
    reference = _text(reference)
    version = _locked_version(template_id, number)
    _lock_actor(actor)
    _require_draft(version)
    read_template(template_id, number=number)
    current = _effective(template_id)
    review = TemplateReview(
        template_id=template_id, version=version, baseline_id=current.version_id if current else None,
        submitted_by=actor, reference=reference,
    )
    TemplateReview._writer.bulk_create([review])
    return review


def _transition(review: TemplateReview, status: str) -> None:
    changed = TemplateReview._writer.filter(pk=review.pk, status=review.status).update(status=status)
    if changed != 1:
        raise _conflict()
    review.status = status


@transaction.atomic
def decide_template(
    template_id: UUID, *, number: int, passed: bool, actor: AbstractBaseUser, reason: str, reference: str
) -> TemplateDecision:
    _check_actor(actor)
    if type(passed) is not bool:
        raise ValidationError("请明确通过或驳回。", code="invalid_decision")
    reason, reference = _text(reason), _text(reference)
    # A legacy editor may have saved a later draft. Only rejection can release
    # that freeze, and only for the exact pending version named by the caller.
    version = _locked_version(template_id, number, require_latest=passed)
    _lock_actor(actor)
    review = _reviews().filter(version=version).first()
    if review is None or review.status != Status.PENDING:
        raise _conflict()
    if not passed:
        _check_ownership(review)
        if hasattr(review, "decision"):
            raise _inconsistent()
    else:
        _check_record(review)
        current = _effective(template_id)
        if review.baseline_id != (current.version_id if current else None):
            raise _conflict()
        read_template(template_id, number=number)
        if current:
            _transition(current, Status.SUPERSEDED)

    _transition(review, Status.EFFECTIVE if passed else Status.REJECTED)
    decision = TemplateDecision(
        review=review, passed=passed, actor=actor, reason=reason, reference=reference,
    )
    TemplateDecision._writer.bulk_create([decision])
    return decision


@transaction.atomic
def copy_template_draft(
    template_id: UUID, *, number: int, actor: AbstractBaseUser, reason: str
) -> TemplateVersion:
    """Start a new draft from the latest reviewed version, leaving all decisions behind."""
    _check_actor(actor)
    reason = _text(reason)
    version = _locked_version(template_id, number)
    _lock_actor(actor)
    review = _reviews().filter(version=version).first()
    if review is None or review.status not in (Status.EFFECTIVE, Status.REJECTED):
        raise _conflict()
    _check_record(review)
    if TemplateReview.objects.filter(template_id=template_id, status=Status.PENDING).exists():
        raise _conflict()
    snapshot = read_template(template_id, number=number)
    draft = replace(snapshot.prepared.draft, reason=reason)
    return _append(version.template, number + 1, replace(snapshot.prepared, draft=draft), actor)


@dataclass(frozen=True)
class SubmissionRecord:
    actor_id: int
    at: datetime
    reference: str
    baseline_number: int | None


@dataclass(frozen=True)
class DecisionRecord:
    actor_id: int
    at: datetime
    reference: str
    passed: bool
    reason: str


@dataclass(frozen=True)
class TemplateStatus:
    template_id: UUID
    number: int
    created_by_id: int
    created_at: datetime
    status: str
    submission: SubmissionRecord | None
    decision: DecisionRecord | None


def template_status(template_id: UUID, *, number: int) -> TemplateStatus:
    """Read the review trail even when the draft's catalog is no longer readable."""
    if not isinstance(template_id, UUID) or type(number) is not int or not 0 < number < 2**31:
        raise _not_found()
    try:
        version = TemplateVersion.objects.get(template_id=template_id, number=number)
    except TemplateVersion.DoesNotExist:
        raise _not_found() from None
    review = _reviews().filter(version=version).first()
    submission = decision = None
    if review is not None:
        _check_record(review)
        submission = SubmissionRecord(
            review.submitted_by_id, review.submitted_at, review.reference,
            review.baseline.number if review.baseline_id is not None else None,
        )
        if review.status != Status.PENDING:
            result = review.decision
            decision = DecisionRecord(
                result.actor_id, result.decided_at, result.reference, result.passed, result.reason,
            )
    return TemplateStatus(
        template_id, number, version.created_by_id, version.created_at,
        review.status if review else "draft", submission, decision,
    )


def effective_template(template_id: UUID) -> TemplateSnapshot | None:
    """Return the exact approved version, independent of more recent draft saves."""
    if not isinstance(template_id, UUID) or not MaintenanceTemplate.objects.filter(pk=template_id).exists():
        raise _not_found()
    current = _effective(template_id)
    if current is None:
        return None
    return read_template(template_id, number=current.version.number)
