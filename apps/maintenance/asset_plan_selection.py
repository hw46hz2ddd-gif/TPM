"""Read-only preview of explicitly selected items for one asset."""

from dataclasses import dataclass
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db.models import F

from apps.assets.models import Asset

from .catalog_reviews import approved_evidence
from .checklist_catalog import ChecklistCadence, ChecklistResponsible
from .models import TemplateReview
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

    def item_paths(self, path: str) -> tuple[str, ...]:
        if not isinstance(self.item_ids, tuple):
            return ()
        return tuple(f"{path}.item_ids[{i}]" for i in range(len(self.item_ids)))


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
    item_paths: tuple[str, ...] = ()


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


def _positions(
    item_ids: tuple[int, ...], template_id: UUID | None, path: str, issues: list[SelectionIssue],
) -> dict[int, int]:
    positions = {}
    for index, key in enumerate(item_ids):
        field = f"{path}.item_ids[{index}]"
        if type(key) is not int or key <= 0:
            issues.append(SelectionIssue("invalid_selection", field, template_id))
        elif key in positions:
            first = f"{path}.item_ids[{positions[key]}]"
            issues.append(SelectionIssue("duplicate_item", field, template_id, first))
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


def _unavailable(
    choice: TemplateChoice, path: str, code: str, issues: list[SelectionIssue], warnings: list[SelectionIssue],
) -> None:
    # Keep the input locations without displaying any unverified template content.
    target = warnings if choice.item_ids == () else issues
    target.append(SelectionIssue(code, path, choice.template_id, item_paths=choice.item_paths(path)))


def _current_numbers(keys: list[UUID]) -> dict[UUID, int]:
    # One statement gives all loaded templates a common observation point.
    # A future save must still revalidate in its own transaction.
    return dict(TemplateReview.objects.filter(
        template_id__in=keys, status=TemplateReview.Status.EFFECTIVE,
        version__template_id=F("template_id"), decision__passed=True,
    ).values_list("template_id", "version__number"))


def _read_choices(
    templates: tuple[TemplateChoice, ...], catalog: ApprovedCatalog | None,
    issues: list[SelectionIssue], warnings: list[SelectionIssue],
) -> tuple[SelectionSource, ...]:
    seen = {}
    loaded = {}
    for index, choice in enumerate(templates):
        path = f"templates[{index}]"
        if not isinstance(choice, TemplateChoice):
            issues.append(SelectionIssue("invalid_selection", path))
            continue
        key = choice.template_id if isinstance(choice.template_id, UUID) else None
        first = seen.setdefault(key, path) if key is not None else None
        if key is None:
            issues.append(SelectionIssue("invalid_selection", f"{path}.template_id"))
        elif first != path:
            issues.append(SelectionIssue("duplicate_template", path, key, first))
        valid_number = type(choice.number) is int and choice.number > 0
        if not valid_number:
            issues.append(SelectionIssue("invalid_selection", f"{path}.number", key))
        if not isinstance(choice.item_ids, tuple):
            issues.append(SelectionIssue("invalid_selection", f"{path}.item_ids", key))
            continue
        positions = _positions(choice.item_ids, key, path, issues)
        if key is None or first != path or not valid_number or catalog is None:
            continue
        try:
            snapshot = _load(choice, catalog)
        except ValidationError as error:
            _unavailable(choice, path, error.code, issues, warnings)
            continue
        members = {s.id for s in snapshot.prepared.sources}
        for item_id, offset in positions.items():
            if item_id not in members:
                issues.append(SelectionIssue("unknown_item", f"{path}.item_ids[{offset}]", key))
        loaded[index] = (snapshot, positions)

    current = _current_numbers([snapshot.template_id for snapshot, _ in loaded.values()])
    sources = []
    for index, (snapshot, positions) in loaded.items():
        key = snapshot.template_id
        if current.get(key) != snapshot.number:
            _unavailable(templates[index], f"templates[{index}]", "template_changed", issues, warnings)
            continue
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
    """Verify an explicit selection without saving a draft or pinning future approvals."""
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
        paths = tuple(
            path for index, choice in enumerate(templates) if isinstance(choice, TemplateChoice)
            for path in choice.item_paths(f"templates[{index}]")
        )
        issues.append(SelectionIssue("catalog_unapproved", "catalog_id", item_paths=paths))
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
