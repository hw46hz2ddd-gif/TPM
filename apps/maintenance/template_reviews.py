"""Internal template review records. No production identity or authorization checks."""

from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from .catalog_versions import _check_actor, _required_text
from .models import TemplateDecision, TemplateReview
from .template_versions import _conflict, _inconsistent, _locked_latest, _require_draft, read_template

Status = TemplateReview.Status


def _text(value: str) -> str:
    value = _required_text(value)
    if "\x00" in value:
        raise ValidationError("文本中不能包含空字符。", code="required")
    return value


def _reviews():
    return TemplateReview.objects.select_related("version", "baseline", "decision")


def _check_links(review: TemplateReview) -> None:
    if review.version.template_id != review.template_id:
        raise _inconsistent()
    if review.baseline_id is not None and (
        review.baseline.template_id != review.template_id or review.baseline.number >= review.version.number
    ):
        raise _inconsistent()


def _check_record(review: TemplateReview) -> None:
    _check_links(review)
    if not review.reference.strip():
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


def _effective(template_id: UUID) -> TemplateReview | None:
    # Check the most recent approval as well as its state. A damaged terminal
    # record must not turn a previously approved template into an unapproved one.
    current = _reviews().filter(
        Q(template_id=template_id) | Q(version__template_id=template_id),
        Q(status__in=[Status.EFFECTIVE, Status.SUPERSEDED]) | Q(decision__passed=True),
    ).order_by("-version__number").first()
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
    version = _locked_latest(template_id, number)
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
    version = _locked_latest(template_id, number)
    review = _reviews().filter(version=version).first()
    if review is None or review.status != Status.PENDING:
        raise _conflict()
    _check_links(review)
    if hasattr(review, "decision"):
        raise _inconsistent()

    # A rejection must remain possible even when approval evidence has gone stale.
    if passed:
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
