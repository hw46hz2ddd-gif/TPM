"""Internal template review records. No production identity or authorization checks."""

from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import transaction

from .catalog_versions import _check_actor, _required_text
from .models import TemplateReview
from .template_versions import _inconsistent, _locked_latest, _require_draft, read_template


def _text(value: str) -> str:
    value = _required_text(value)
    if "\x00" in value:
        raise ValidationError("文本中不能包含空字符。", code="required")
    return value


@transaction.atomic
def submit_template(
    template_id: UUID, *, number: int, actor: AbstractBaseUser, reference: str
) -> TemplateReview:
    _check_actor(actor)
    reference = _text(reference)
    version = _locked_latest(template_id, number)
    _require_draft(version)
    read_template(template_id, number=number)
    current = TemplateReview.objects.filter(
        template_id=template_id, status=TemplateReview.Status.EFFECTIVE
    ).select_related("version").first()
    if current and current.version.template_id != template_id:
        raise _inconsistent()
    review = TemplateReview(
        template_id=template_id, version=version, baseline_id=current.version_id if current else None,
        submitted_by=actor, reference=reference,
    )
    TemplateReview._writer.bulk_create([review])
    return review
