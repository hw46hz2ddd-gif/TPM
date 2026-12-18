"""Read-only preview of explicitly selected items for one asset."""

from dataclasses import dataclass
from uuid import UUID

from django.core.exceptions import ValidationError

from apps.assets.models import Asset

from .catalog_reviews import approved_evidence
from .checklist_catalog import ChecklistCadence, ChecklistResponsible
from .selection_comparison import SelectionSource, TaskGroup, compare_selections
from .template_reviews import effective_template
from .template_validation import CatalogIdentity
from .template_versions import TemplateSnapshot


@dataclass(frozen=True)
class TemplateChoice:
    template_id: UUID
    number: int
    item_ids: tuple[int, ...] | None = None

    def __post_init__(self):
        if isinstance(self.item_ids, list):
            object.__setattr__(self, "item_ids", tuple(self.item_ids))


@dataclass(frozen=True)
class AssetRef:
    id: UUID
    asset_code: str
    name: str


@dataclass(frozen=True)
class ApprovedCatalog:
    id: UUID
    identity: CatalogIdentity
    round_no: int


@dataclass(frozen=True)
class SelectionIssue:
    code: str
    path: str
    template_id: UUID | None = None
    first_path: str | None = None
    task_key: str | None = None


@dataclass(frozen=True)
class SelectionCounts:
    operator: int
    maintenance: int


@dataclass(frozen=True)
class SelectionPreview:
    asset: AssetRef | None
    catalog: ApprovedCatalog | None
    issues: tuple[SelectionIssue, ...]
    warnings: tuple[SelectionIssue, ...]
    groups: tuple[TaskGroup, ...]
    items: tuple[SelectionSource, ...]
    counts: SelectionCounts | None

    @property
    def is_valid(self) -> bool:
        return not self.issues


def _asset(asset_id: UUID) -> AssetRef | None:
    if isinstance(asset_id, UUID):
        row = Asset.objects.filter(pk=asset_id).values_list("id", "asset_code", "name").first()
        if row:
            return AssetRef(*row)
    return None


def _catalog(catalog_id: UUID) -> ApprovedCatalog | None:
    if isinstance(catalog_id, UUID):
        evidence = approved_evidence(catalog_id)
        if evidence:
            return ApprovedCatalog(catalog_id, evidence[0].identity, evidence[0].round_no)
    return None


def _sources(index: int, snapshot: TemplateSnapshot, positions: dict[int, int]):
    draft = snapshot.prepared.draft
    pairs = zip(draft.items, snapshot.prepared.sources, strict=True)
    for position, (item, source) in enumerate(pairs, 1):
        yield SelectionSource(
            index, snapshot.template_id, snapshot.number, draft.name, draft.source_ref, draft.source_version,
            position, source, item.acceptance, item.steps, positions.get(source.id),
        )


def _positions(choice: TemplateChoice, path: str, issues: list[SelectionIssue]) -> dict[int, int]:
    positions = {}
    for index, key in enumerate(choice.item_ids):
        field = f"{path}.item_ids[{index}]"
        if type(key) is not int or key <= 0:
            issues.append(SelectionIssue("invalid_selection", field, choice.template_id))
        elif key in positions:
            first = f"{path}.item_ids[{positions[key]}]"
            issues.append(SelectionIssue("duplicate_item", field, choice.template_id, first))
        else:
            positions[key] = index
    return positions


def _load(choice: TemplateChoice, catalog: ApprovedCatalog) -> TemplateSnapshot:
    snapshot = effective_template(choice.template_id)
    if snapshot is None:
        raise ValidationError("模板尚未生效。", code="template_not_effective")
    if snapshot.number != choice.number:
        raise ValidationError("生效版已变更，请重新选择。", code="template_changed")
    prepared = snapshot.prepared
    if (prepared.draft.catalog_id != catalog.id or prepared.round_no != catalog.round_no
            or any(s.version.identity != catalog.identity for s in prepared.sources)):
        raise ValidationError("模板与所选目录或审批轮次不符。", code="catalog_mismatch")
    return snapshot


def _read_choices(templates, catalog, issues, warnings):
    seen = {}
    sources = []
    for index, choice in enumerate(templates):
        path = f"templates[{index}]"
        if not isinstance(choice, TemplateChoice) or not isinstance(choice.template_id, UUID):
            issues.append(SelectionIssue("invalid_selection", path))
            continue
        key = choice.template_id
        first = seen.setdefault(key, path)
        if first != path:
            issues.append(SelectionIssue("duplicate_template", path, key, first))
        valid_number = type(choice.number) is int and choice.number > 0
        if not valid_number:
            issues.append(SelectionIssue("invalid_selection", f"{path}.number", key))
        if not isinstance(choice.item_ids, tuple):
            issues.append(SelectionIssue("invalid_selection", f"{path}.item_ids", key))
            continue
        positions = _positions(choice, path, issues)
        if first != path or not valid_number or catalog is None:
            continue
        try:
            snapshot = _load(choice, catalog)
        except ValidationError as error:
            # Only an explicitly empty selection may fail as a comparison warning.
            target = warnings if choice.item_ids == () else issues
            target.append(SelectionIssue(error.code, path, key))
            continue
        members = {s.id for s in snapshot.prepared.sources}
        for item_id, offset in positions.items():
            if item_id not in members:
                issues.append(SelectionIssue("unknown_item", f"{path}.item_ids[{offset}]", key))
        sources.extend(_sources(index, snapshot, positions))
    return tuple(sources)


def _diagnose(group: TaskGroup, issues: list[SelectionIssue], warnings: list[SelectionIssue]) -> None:
    duplicates = []
    for entry in group.entries:
        row = entry.row
        if not row.selected:
            code = "alternative_differs" if entry.differences else "alternative_identical"
            warnings.append(SelectionIssue(code, row.path, row.template_id, task_key=group.task_key))
        elif row is not group.reference:
            duplicates.append(entry)
    if duplicates:
        differing = next((entry for entry in duplicates if entry.differences), None)
        code = "requirements_conflict" if differing else "duplicate_task"
        row = (differing or duplicates[0]).row
        issues.append(SelectionIssue(code, row.path, row.template_id, group.reference.path, group.task_key))


def preview_asset_selection(
    asset_id: UUID, *, catalog_id: UUID, templates: tuple[TemplateChoice, ...],
) -> SelectionPreview:
    issues = []
    warnings = []
    if not isinstance(templates, (tuple, list)):
        issues.append(SelectionIssue("invalid_selection", "templates"))
        templates = ()
    else:
        templates = tuple(templates)
        if all(isinstance(c, TemplateChoice) and c.item_ids == () for c in templates):
            issues.append(SelectionIssue("empty_selection", "templates"))

    asset = _asset(asset_id)
    if asset is None:
        issues.append(SelectionIssue("asset_not_found", "asset_id"))
    catalog = _catalog(catalog_id)
    if catalog is None:
        issues.append(SelectionIssue("catalog_unapproved", "catalog_id"))
    sources = _read_choices(templates, catalog, issues, warnings)
    groups = compare_selections(sources)
    for group in groups:
        _diagnose(group, issues, warnings)
    selected = tuple(row for row in sources if row.selected)
    for row in selected:
        if row.source.item.cadence == ChecklistCadence.OTHER:
            warnings.append(SelectionIssue("cadence_required", row.path, row.template_id))

    items = () if issues else selected
    counts = None if issues else SelectionCounts(
        sum(row.source.item.responsible == ChecklistResponsible.OPERATOR for row in items),
        sum(row.source.item.responsible == ChecklistResponsible.MAINTENANCE for row in items),
    )
    return SelectionPreview(asset, catalog, tuple(issues), tuple(warnings), groups, items, counts)
