"""Save complete draft revisions without approving plans or creating assignments."""

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction

from .catalog_versions import _check_actor
from .models import MaintenanceTemplate, TemplateItem, TemplateStep, TemplateVersion
from .template_drafts import PreparedDraft, TemplateDraft, prepare_draft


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
