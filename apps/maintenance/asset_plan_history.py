"""Read pinned selections independently of which template version is effective today."""

from dataclasses import dataclass
from datetime import datetime
from itertools import groupby
from uuid import UUID

from django.core.exceptions import ValidationError

from . import read_evidence
from .asset_plan_selection import AssetRef, TemplateChoice, _asset, _current_numbers, _sources
from .checklist_catalog import task_key
from .models import AssetPlanVersion, PlanItem, TemplateReview
from .selection_comparison import SelectionSource, TaskGroup, compare_selections
from .template_reviews import _effective, template_status
from .template_versions import read_template


@dataclass(frozen=True)
class DraftSummary:
    number: int
    catalog_id: UUID
    round_no: int
    created_by_id: int
    created_at: datetime
    reason: str
    item_count: int


def _summary(version: AssetPlanVersion) -> DraftSummary:
    return DraftSummary(version.number, version.catalog_id, version.review.round_no, version.created_by_id,
                        version.created_at, version.reason, version.item_count)


@dataclass(frozen=True)
class Replacement:
    template_id: UUID
    number: int
    current_number: int


@dataclass(frozen=True)
class PlanDraft:
    asset: AssetRef
    summary: DraftSummary
    templates: tuple[TemplateChoice, ...]
    items: tuple[SelectionSource, ...]
    groups: tuple[TaskGroup, ...]
    replacements: tuple[Replacement, ...]


def _require_asset(asset_id: UUID) -> AssetRef:
    asset = _asset(asset_id)
    if asset is None:
        raise ValidationError("找不到指定设备。", code="asset_not_found")
    return asset


def _versions(asset_id: UUID):
    return AssetPlanVersion.objects.filter(plan__asset_id=asset_id).select_related("review").order_by("-number")


def asset_plan_history(asset_id: UUID) -> tuple[DraftSummary, ...]:
    """Summaries stay available even when a draft's detail needs investigation."""
    asset = _require_asset(asset_id)
    return tuple(_summary(version) for version in _versions(asset.id))


def _inconsistent(number: int, reason: str) -> ValidationError:
    return ValidationError("第 %(number)s 稿无法核实，%(reason)s。", code="plan_inconsistent",
                           params={"number": number, "reason": reason})


def _pinned_rows(version, index, rows):
    template = rows[0].template_item.version
    key = template.template_id
    if (template.catalog_id != version.catalog_id or template.review_id != version.review_id
            or any(row.template_item.version_id != template.pk for row in rows)):
        raise _inconsistent(version.number, "模板版本或目录审批轮次不符")
    try:
        status = template_status(key, number=template.number)
        # Check the chain up to today's approval as well as the original one.
        current = _effective(key)
        snapshot = read_template(key, number=template.number)
    except ValidationError as exc:
        raise _inconsistent(version.number, "模板内容或审批记录不完整") from exc

    if current is None or status.status not in (TemplateReview.Status.EFFECTIVE, TemplateReview.Status.SUPERSEDED):
        raise _inconsistent(version.number, "缺少有效的模板批准记录")
    # The direct successor bounds the interval even after several replacements.
    # Equal timestamps cannot distinguish two operations at the same clock precision.
    replaced_before_save = status.status == TemplateReview.Status.SUPERSEDED and TemplateReview.objects.filter(
        template_id=key, baseline=template, decision__passed=True, decision__decided_at__lt=version.created_at,
    ).exists()
    if status.decision.at > version.created_at or replaced_before_save:
        raise _inconsistent(version.number, "保存时所选模板版本尚未生效或已被替代")

    ids = tuple(row.template_item.catalog_item_id for row in rows)
    positions = {item_id: i for i, item_id in enumerate(ids)}
    sources = tuple(_sources(index, snapshot, positions))
    checked = [source for source in sources if source.selected]
    if len(checked) != len(rows):
        raise _inconsistent(version.number, "模板项目缺失或重复")
    for row, source in zip(rows, checked, strict=True):
        if (row.template_item.position != source.position or row.template_item.catalog_item_id != source.source.id
                or row.task.task_key != task_key(source.source.item.task_id)):
            raise _inconsistent(version.number, "项目顺序或任务编号不符")
    return TemplateChoice(key, template.number, ids), sources


def _restore(asset: AssetRef, version: AssetPlanVersion) -> PlanDraft:
    return _restore_with_items(asset, version)[0]


def _restore_with_items(asset: AssetRef, version: AssetPlanVersion) -> tuple[PlanDraft, list[PlanItem]]:
    # Positive, unique revision numbers make the count sufficient to detect gaps.
    history = AssetPlanVersion.objects.filter(plan_id=version.plan_id, number__lte=version.number)
    if history.count() != version.number:
        raise _inconsistent(version.number, "修订号不连续")
    rows = list(version.items.select_related("task", "template_item__version").order_by("position"))
    if not rows or len(rows) != version.item_count:
        raise _inconsistent(version.number, "明细数量不符")
    if not version.reason.strip() or "\x00" in version.reason or version.review.version_id != version.catalog_id:
        raise _inconsistent(version.number, "变更原因或目录审批轮次不符")
    for position, row in enumerate(rows, 1):
        if row.position != position or row.task.asset_id != asset.id:
            raise _inconsistent(version.number, "明细位置或设备归属不符")

    choices = {}
    sources = []
    for key, members in groupby(rows, key=lambda row: row.template_item.version.template_id):
        if key in choices:
            raise _inconsistent(version.number, "同一模板分组不连续")
        choice, group_sources = _pinned_rows(version, len(choices), list(members))
        choices[key] = choice
        sources.extend(group_sources)

    current = _current_numbers(list(choices))
    if (evidence := read_evidence.current.get()) is not None:
        evidence.effective.append((version.pk, tuple(sorted(current.items()))))
    if current.keys() != choices.keys():
        raise _inconsistent(version.number, "生效模板不完整")
    replacements = tuple(
        Replacement(key, choice.number, current[key])
        for key, choice in choices.items() if current[key] != choice.number
    )
    draft = PlanDraft(asset, _summary(version), tuple(choices.values()), tuple(s for s in sources if s.selected),
                      compare_selections(tuple(sources)), replacements)
    return draft, rows


def _require_version(asset: AssetRef, number: int | None) -> AssetPlanVersion:
    versions = _versions(asset.id)
    if number is not None:
        if type(number) is not int or not 0 < number < 2**31:
            raise ValidationError("草稿修订号无效。", code="plan_not_found")
        versions = versions.filter(number=number)
    version = versions.first()
    if version is None:
        raise ValidationError("找不到指定草稿。", code="plan_not_found")
    return version


def read_asset_plan_draft(asset_id: UUID, *, number: int | None = None) -> PlanDraft:
    asset = _require_asset(asset_id)
    return _restore(asset, _require_version(asset, number))
