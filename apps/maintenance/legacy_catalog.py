"""Resolve a task within a single verified catalog, keeping candidates unbound."""

from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID

from django.core.exceptions import ValidationError

from .asset_plan_selection import ApprovedCatalog
from .catalog_comparison import SourceItem, load_snapshots
from .catalog_reviews import approved_evidence
from .checklist_catalog import SHEET_ORDER
from .legacy_rows import Issue, PreparedRow


@dataclass(frozen=True)
class CatalogIndex:
    catalog_id: UUID
    approved: ApprovedCatalog | None
    problem: Issue | None
    by_key: dict[str, SourceItem]
    by_description: dict[str, tuple[SourceItem, ...]]


@dataclass(frozen=True)
class TaskMatch:
    target: SourceItem | None
    candidates: tuple[SourceItem, ...]
    allow_draft: bool
    allow_period: bool
    issues: tuple[Issue, ...]


def load_catalog(catalog_id: UUID) -> CatalogIndex:
    def unavailable(code):
        problem = Issue(code, "catalog_id", "目录无法核对，请核实版本、整本快照与最新批准证据")
        return CatalogIndex(catalog_id, None, problem, {}, {})

    try:
        items = load_snapshots({catalog_id})[catalog_id]
    except ValidationError as exc:
        if getattr(exc, "code", None) not in ("catalog_not_found", "catalog_inconsistent"):
            raise
        return unavailable(exc.code)
    evidence = approved_evidence(catalog_id)
    if evidence is None:
        return unavailable("catalog_unapproved")
    engineering, business = evidence
    identity = next(iter(items.values())).version.identity
    if engineering.identity != identity or business.identity != identity or engineering.round_no != business.round_no:
        return unavailable("catalog_inconsistent")
    approved = ApprovedCatalog(catalog_id, identity, business.round_no)
    descriptions = defaultdict(list)
    for source in sorted(items.values(), key=lambda s: (SHEET_ORDER.index(s.item.sheet_name), s.item.source_row_number)):
        descriptions[source.item.description_cn.strip()].append(source)
    return CatalogIndex(catalog_id, approved, None, items, {k: tuple(v) for k, v in descriptions.items()})


def match_task(row: PreparedRow, catalog: CatalogIndex) -> TaskMatch:
    if catalog.problem:
        return TaskMatch(None, (), False, False, (catalog.problem,))
    target = catalog.by_key.get(row.task_key)
    if not target:
        code = "task_unknown"
        if not row.task_key:
            invalid = any(i.path == "task_id" and i.code == "invalid_field" for i in row.issues)
            code = "task_invalid" if invalid else "task_missing"
        candidates = catalog.by_description.get(row.description, ())
        issue = Issue(code, "task_id", "请人工确认任务编号，同名候选仅供参考")
        return TaskMatch(None, candidates, False, False, (issue,))

    issues = []
    item = target.item
    if row.description and row.description != item.description_cn.strip():
        issues.append(Issue("description_changed", "description_cn", "请核对同号任务的中文描述"))
    if row.responsible and row.responsible != item.responsible:
        issues.append(Issue("responsible_changed", "responsible", "请核对任务职责"))
    bad_description = any(i.path == "description_cn" and i.code == "invalid_field" for i in row.issues)
    allow = row.responsible is not None and not issues and not bad_description
    if row.cadence and row.cadence != item.cadence:
        issues.append(Issue("cadence_changed", "cadence", "请核对来源频次分组变化"))
    return TaskMatch(target, (), allow, allow and row.cadence is not None, tuple(issues))
