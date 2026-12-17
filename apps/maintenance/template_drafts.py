"""Validate a complete draft against persisted, approved catalog rows."""

from dataclasses import dataclass
from uuid import UUID

from django.core.exceptions import ValidationError

from .catalog_comparison import SourceItem, load_snapshots
from .catalog_reviews import approved_evidence
from .models import CatalogReview


@dataclass(frozen=True)
class StepDraft:
    action: str
    standard: str
    pass_criteria: str
    result_requirement: str


@dataclass(frozen=True)
class ItemDraft:
    catalog_item_id: int
    acceptance: str
    steps: tuple[StepDraft, ...]


@dataclass(frozen=True)
class TemplateDraft:
    catalog_id: UUID
    name: str
    scope: str
    source_ref: str
    source_version: str
    reason: str
    items: tuple[ItemDraft, ...]


@dataclass(frozen=True)
class PreparedDraft:
    draft: TemplateDraft
    review_id: int
    round_no: int
    sources: tuple[SourceItem, ...]


def _invalid(path: str) -> ValidationError:
    return ValidationError(f"模板内容缺失或格式不正确：{path}。", code="invalid_draft")


def _text(value: str, path: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise _invalid(path)
    return value.strip()


def _step(step: StepDraft, path: str) -> StepDraft:
    if not isinstance(step, StepDraft):
        raise _invalid(path)
    return StepDraft(
        _text(step.action, f"{path}.action"),
        _text(step.standard, f"{path}.standard"),
        _text(step.pass_criteria, f"{path}.pass_criteria"),
        _text(step.result_requirement, f"{path}.result_requirement"),
    )


def prepare_draft(draft: TemplateDraft) -> PreparedDraft:
    if not isinstance(draft, TemplateDraft) or not isinstance(draft.catalog_id, UUID):
        raise _invalid("catalog_id")
    if not isinstance(draft.items, tuple) or not draft.items:
        raise _invalid("items")

    pair = approved_evidence(draft.catalog_id)
    if pair is None:
        raise ValidationError("目录缺少同一轮完整的审批记录。", code="catalog_unapproved")
    round_no = pair[0].round_no
    review = CatalogReview.objects.only("id").get(version_id=draft.catalog_id, round_no=round_no)
    snapshot = load_snapshots({draft.catalog_id})[draft.catalog_id]
    by_id = {source.id: source for source in snapshot.values()}

    items = []
    sources = []
    for i, item in enumerate(draft.items):
        path = f"items[{i}]"
        if not isinstance(item, ItemDraft):
            raise _invalid(path)
        key = item.catalog_item_id
        # Consume each selected row exactly once, even if two IDs look alike.
        source = by_id.pop(key, None) if type(key) is int and key > 0 else None
        if source is None:
            raise ValidationError(f"{path}.catalog_item_id 不属于本目录或已重复。", code="invalid_selection")
        acceptance = _text(item.acceptance, f"{path}.acceptance")
        if not isinstance(item.steps, tuple) or not item.steps:
            raise _invalid(f"{path}.steps")
        steps = tuple(_step(s, f"{path}.steps[{j}]") for j, s in enumerate(item.steps))
        items.append(ItemDraft(key, acceptance, steps))
        sources.append(source)

    cleaned = TemplateDraft(
        draft.catalog_id, _text(draft.name, "name"), _text(draft.scope, "scope"),
        _text(draft.source_ref, "source_ref"), _text(draft.source_version, "source_version"),
        _text(draft.reason, "reason"), tuple(items),
    )
    return PreparedDraft(cleaned, review.pk, round_no, tuple(sources))
