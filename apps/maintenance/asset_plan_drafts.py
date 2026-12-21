"""Persist full, verified asset selections. A save never approves a plan."""

from dataclasses import dataclass
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import transaction

from apps.assets.models import Asset

from .asset_plan_history import DraftSummary, _inconsistent, _restore, _summary
from .asset_plan_selection import AssetRef, SelectionIssue, SelectionPreview, TemplateChoice, preview_asset_selection
from .catalog_versions import _check_actor
from .simulation_chain import assert_editable
from .simulation_changes import selection_key
from .checklist_catalog import task_key
from .models import (
    AssetPlan, AssetPlanVersion, AssetTask, CatalogReview, MaintenanceTemplate, PlanItem, TemplateItem, TemplateReview,
)
from .selection_comparison import SelectionSource
from .template_reviews import _lock_actor, _text


@dataclass(frozen=True)
class SavedDraft:
    asset: AssetRef
    summary: DraftSummary
    items: tuple[SelectionSource, ...]
    warnings: tuple[SelectionIssue, ...]


class InvalidSelection(ValidationError):
    def __init__(self, preview: SelectionPreview):
        self.preview = preview
        super().__init__("请先处理勾选预览中的问题。", code="plan_selection_invalid")


class PlanConflict(ValidationError):
    def __init__(self, current_number: int):
        self.current_number = current_number
        super().__init__("设备草稿修订号已变化，请重新读取。", code="plan_conflict",
                         params={"current_number": current_number})


def _lock_asset(asset_id: UUID) -> Asset:
    if isinstance(asset_id, UUID):
        asset = Asset.objects.select_for_update().filter(pk=asset_id).first()
        if asset:
            return asset
    raise ValidationError("找不到指定设备。", code="asset_not_found")


def _lock_sources(templates, current: AssetPlanVersion | None) -> set[UUID]:
    ids = {
        choice.template_id for choice in templates
        if isinstance(choice, TemplateChoice) and isinstance(choice.template_id, UUID)
        and isinstance(choice.item_ids, tuple) and choice.item_ids
    }
    if current:
        ids.update(current.items.values_list("template_item__version__template_id", flat=True))
    return set(MaintenanceTemplate.objects.select_for_update().filter(pk__in=ids)
               .order_by("pk").values_list("pk", flat=True))


def _resolve(preview: SelectionPreview, locked: set[UUID]):
    """Resolve each checked row to its precise template item, never just its task key."""
    catalog = preview.catalog
    review = CatalogReview.objects.get(version_id=catalog.id, round_no=catalog.round_no)
    candidates = TemplateItem.objects.select_related("version__submission__decision", "catalog_item").filter(
        version__template_id__in=locked, version__review=review, version__catalog_id=catalog.id,
        version__submission__status=TemplateReview.Status.EFFECTIVE,
        catalog_item_id__in=[row.source.id for row in preview.items],
    )
    by_source = {(t.version.template_id, t.version.number, t.catalog_item_id): t for t in candidates}
    resolved = {}
    for row in preview.items:
        key = task_key(row.source.item.task_id)
        item = by_source.get((row.template_id, row.number, row.source.id))
        if (item is None or item.position != row.position or item.catalog_item.version_id != catalog.id
                or item.catalog_item.task_key != key or key in resolved):
            raise ValidationError("所选模板项目与已核对的来源不一致。", code="plan_source_invalid")
        resolved[key] = item
    return review, resolved


def _append(plan, number, review, resolved, actor, reason):
    asset_id = plan.asset_id
    tasks = {t.task_key: t for t in AssetTask.objects.filter(asset_id=asset_id, task_key__in=resolved)}
    missing = [AssetTask(asset_id=asset_id, task_key=key) for key in resolved if key not in tasks]
    tasks.update((t.task_key, t) for t in AssetTask._writer.bulk_create(missing))
    version = AssetPlanVersion(
        plan=plan, number=number, catalog_id=review.version_id, review=review, created_by=actor,
        reason=reason, item_count=len(resolved),
    )
    AssetPlanVersion._writer.bulk_create([version])
    if any(item.version.submission.decision.decided_at > version.created_at for item in resolved.values()):
        raise ValidationError("模板批准时间晚于草稿保存时间。", code="plan_source_invalid")
    PlanItem._writer.bulk_create([
        PlanItem(version=version, task=tasks[key], template_item=item, position=i)
        for i, (key, item) in enumerate(resolved.items(), 1)
    ])
    return version


@transaction.atomic
def save_asset_plan_draft(
    asset_id: UUID, *, catalog_id: UUID, templates: tuple[TemplateChoice, ...],
    expected_number: int, actor: AbstractBaseUser, reason: str,
    expected_round: int = 0,
) -> SavedDraft:
    if type(expected_number) is not int or not 0 <= expected_number < 2**31:
        raise ValidationError("预期修订号必须为非负整数。", code="invalid_number")
    reason = _text(reason)
    _check_actor(actor)
    if isinstance(templates, list):
        templates = tuple(templates)

    # Lock the asset even if it has no plan yet. Concurrent first saves share this row.
    asset = _lock_asset(asset_id)
    plan = AssetPlan.objects.select_for_update().filter(asset=asset).first()
    chain = assert_editable(asset_id, expected_round)
    current = plan.versions.select_related("review").order_by("-number").first() if plan else None
    if plan and current is None:
        raise _inconsistent(0, "计划缺失全部修订")
    number = current.number if current else 0
    if expected_number != number:
        raise PlanConflict(number)

    locked = _lock_sources(templates if isinstance(templates, tuple) else (), current)
    _lock_actor(actor)
    if current:
        # The latest draft must be readable even if every old selection is being removed.
        original = _restore(AssetRef(asset.pk, asset.asset_code, asset.name), current)
    preview = preview_asset_selection(asset_id, catalog_id=catalog_id, templates=templates)
    if not preview.is_valid or not preview.items:
        raise InvalidSelection(preview)
    review, resolved = _resolve(preview, locked)
    if current and chain.head and selection_key(original.items) == selection_key(preview.items):
        raise ValidationError("勾选来源未改变，请在原稿修订。", code="simulation_selection_unchanged")
    if plan is None:
        plan, = AssetPlan._writer.bulk_create([AssetPlan(asset=asset)])
    version = _append(plan, number + 1, review, resolved, actor, reason)
    return SavedDraft(preview.asset, _summary(version), preview.items, preview.warnings)
