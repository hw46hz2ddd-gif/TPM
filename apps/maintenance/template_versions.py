"""Save complete draft revisions without approving plans or creating assignments."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Prefetch, Q

from .catalog_versions import _check_actor
from .models import MaintenanceTemplate, TemplateItem, TemplateReview, TemplateStep, TemplateVersion
from .template_drafts import ItemDraft, PreparedDraft, StepDraft, TemplateDraft, prepare_draft


def _append(
    template: MaintenanceTemplate, number: int, prepared: PreparedDraft, actor: AbstractBaseUser
) -> TemplateVersion:
    """The caller owns a new or locked template in the current transaction."""
    draft = prepared.draft
    version = TemplateVersion(
        template=template, number=number, catalog_id=draft.catalog_id, review_id=prepared.review_id,
        name=draft.name, scope=draft.scope, source_ref=draft.source_ref, source_version=draft.source_version,
        reason=draft.reason, created_by=actor, item_count=len(draft.items),
    )
    TemplateVersion._writer.bulk_create([version])
    items = TemplateItem._writer.bulk_create([
        TemplateItem(version=version, position=i, catalog_item_id=item.catalog_item_id,
                     acceptance=item.acceptance, step_count=len(item.steps))
        for i, item in enumerate(draft.items, 1)
    ])
    TemplateStep._writer.bulk_create([
        TemplateStep(item=row, position=j, action=step.action, standard=step.standard,
                     pass_criteria=step.pass_criteria, result_requirement=step.result_requirement)
        for row, item in zip(items, draft.items, strict=True)
        for j, step in enumerate(item.steps, 1)
    ])
    return version


@transaction.atomic
def create_template(draft: TemplateDraft, *, actor: AbstractBaseUser) -> TemplateVersion:
    _check_actor(actor)
    prepared = prepare_draft(draft)
    template = MaintenanceTemplate()
    MaintenanceTemplate._writer.bulk_create([template])
    return _append(template, 1, prepared, actor)


def _not_found() -> ValidationError:
    return ValidationError("找不到指定的模板或版本。", code="template_not_found")


def _conflict() -> ValidationError:
    return ValidationError("模板版号或送审状态已变化，请重新读取。", code="template_conflict")


def _locked_version(template_id: UUID, number: int, *, require_latest: bool = True) -> TemplateVersion:
    """All writes to an existing template take its parent lock before reading state."""
    if not isinstance(template_id, UUID):
        raise _not_found()
    try:
        template = MaintenanceTemplate.objects.select_for_update().get(pk=template_id)
    except MaintenanceTemplate.DoesNotExist:
        raise _not_found() from None

    if type(number) is not int or not 0 < number < 2**31:
        raise _conflict()
    versions = template.versions.order_by("-number")
    if not require_latest:
        versions = versions.filter(number=number)
    version = versions.first()
    if version is None or version.number != number:
        raise _conflict()
    return version


def _require_draft(version: TemplateVersion) -> None:
    if TemplateReview.objects.filter(
        Q(version=version) | Q(template_id=version.template_id, status=TemplateReview.Status.PENDING)
    ).exists():
        raise _conflict()


@transaction.atomic
def revise_template(
    template_id: UUID, draft: TemplateDraft, *, expected_number: int, actor: AbstractBaseUser
) -> TemplateVersion:
    _check_actor(actor)
    latest = _locked_version(template_id, expected_number)
    _require_draft(latest)
    return _append(latest.template, expected_number + 1, prepare_draft(draft), actor)


@dataclass(frozen=True)
class TemplateSnapshot:
    template_id: UUID
    number: int
    created_by_id: int
    created_at: datetime
    prepared: PreparedDraft


def _inconsistent() -> ValidationError:
    return ValidationError("模板内容或审批来源不一致，请核对原记录。", code="template_inconsistent")


def _ordered(rows: list[TemplateItem] | list[TemplateStep], count: int) -> None:
    if len(rows) != count or any(row.position != i for i, row in enumerate(rows, 1)):
        raise _inconsistent()


def _restore(version: TemplateVersion) -> TemplateDraft:
    rows = list(version.items.all())
    _ordered(rows, version.item_count)
    items = []
    for item in rows:
        steps = list(item.steps.all())
        _ordered(steps, item.step_count)
        items.append(ItemDraft(
            item.catalog_item_id, item.acceptance,
            tuple(StepDraft(s.action, s.standard, s.pass_criteria, s.result_requirement) for s in steps),
        ))
    return TemplateDraft(
        version.catalog_id, version.name, version.scope, version.source_ref, version.source_version,
        version.reason, tuple(items),
    )


def read_template(template_id: UUID, *, number: int | None = None) -> TemplateSnapshot:
    """Resolve one draft once, including its exact catalog and approval round."""
    if not isinstance(template_id, UUID):
        raise _not_found()
    versions = TemplateVersion.objects.filter(template_id=template_id)
    if number is not None:
        if type(number) is not int or not 0 < number < 2**31:
            raise _not_found()
        versions = versions.filter(number=number)

    version = versions.order_by("-number").prefetch_related(
        Prefetch("items", queryset=TemplateItem.objects.order_by("position")),
        Prefetch("items__steps", queryset=TemplateStep.objects.order_by("position")),
    ).first()
    if version is None:
        raise _not_found()

    draft = _restore(version)
    try:
        prepared = prepare_draft(draft)
    except ValidationError as exc:
        raise _inconsistent() from exc
    if prepared.review_id != version.review_id or prepared.draft != draft:
        raise _inconsistent()
    return TemplateSnapshot(template_id, version.number, version.created_by_id, version.created_at, prepared)
