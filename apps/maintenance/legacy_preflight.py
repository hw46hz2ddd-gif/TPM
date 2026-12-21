"""Read-only migration diagnostics from legacy rows to the latest asset drafts."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from uuid import UUID

from . import asset_plan_readiness
from .asset_plan_selection import ApprovedCatalog, AssetRef
from .legacy_assets import Ownership, assign_assets, lookup_assets
from .legacy_catalog import CatalogIndex, TaskMatch, load_catalog, match_task
from .legacy_consistency import BatchCoordinates, capture_evidence, consistent_batch
from .legacy_drafts import DraftIndex, DraftLine, UNVERIFIED, compare_draft, index_draft
from .legacy_duplicates import DuplicateGroup, find_duplicates
from .legacy_rows import Issue, LegacyPlanRow, PreparedRow, prepare_rows
from .legacy_rules import LegacyParameters, assess_legacy
from .readiness_results import ReadinessReport, TemplateRef


@dataclass(frozen=True)
class LegacyLine:
    row: PreparedRow
    task: TaskMatch
    old: LegacyParameters
    draft: DraftLine | None
    related: tuple[int, ...]
    issues: tuple[Issue, ...]
    outcome: str


@dataclass(frozen=True)
class DraftHeader:
    state: str
    draft_number: int
    catalog_id: UUID | None = None
    round_no: int | None = None
    templates: tuple[TemplateRef, ...] = ()
    review_number: int | None = None
    config_number: int | None = None
    inspection_number: int | None = None
    exemption_number: int | None = None


@dataclass(frozen=True)
class AssetGroup:
    asset: AssetRef
    header: DraftHeader | None
    rows: tuple[LegacyLine, ...]


@dataclass(frozen=True)
class Counts:
    total: int
    outcomes: tuple[tuple[str, int], ...]
    risks: tuple[tuple[str, int], ...]
    duplicate_groups: int


@dataclass(frozen=True)
class LegacyPlanReport:
    catalog_id: UUID
    approved: ApprovedCatalog | None
    catalog_problem: Issue | None
    groups: tuple[AssetGroup, ...]
    unassigned: tuple[LegacyLine, ...]
    duplicates: tuple[DuplicateGroup, ...]
    counts: Counts
    external: tuple[tuple[UUID, int, str], ...]
    issues: tuple[tuple[int, Issue], ...]
    scope: str = "仅核对本批旧行，不代表允许迁移、批准或执行"


@dataclass(frozen=True)
class BatchRead:
    report: LegacyPlanReport
    owners: tuple[Ownership, ...]
    catalog: CatalogIndex
    drafts: dict[UUID, ReadinessReport]
    evidence: BatchCoordinates


def _header(index: DraftIndex | None):
    if not index:
        return None
    report = index.report
    if report.state == "draft_required":
        return DraftHeader("尚未建稿", 0)
    if index.blocked == UNVERIFIED:
        return DraftHeader("无法核实", report.draft_number)
    return DraftHeader(report.state, report.draft_number, report.catalog_id, report.round_no, report.templates,
                       report.review_number, report.config_number, report.inspection_number, report.exemption_number)


OUTCOMES = ("来源无法核实", "需人工核对", "仍需补录", "本次可比字段一致")
UNRELIABLE = {
    "asset_conflict", "asset_inconsistent", "source_conflict", "catalog_not_found", "catalog_unapproved",
    "catalog_inconsistent", "draft_inconsistent", "config_inconsistent", "exemption_inconsistent",
}
REVIEW = {
    "source_duplicate", "asset_former", "asset_unknown", "asset_missing", "task_unknown", "task_invalid",
    "task_missing", "description_changed", "responsible_changed", "cadence_changed", "duplicate_task",
    "excluded", "exemption_conflict", "not_selected", "template_replaced", "catalog_changed", "parameter_changed",
}


def _outcome(issues, old, draft):
    codes = {i.code for i in issues}
    if codes & UNRELIABLE:
        return OUTCOMES[0]
    if codes & REVIEW:
        return OUTCOMES[1]
    if (codes - {"current_code_only"} or old.missing or not old.comparable
            or draft is None or draft.config_state != "filled" or draft.missing):
        return OUTCOMES[2]
    return OUTCOMES[3]


def _line(owner, task, old, draft, duplicate):
    row = owner.row
    issues = [*row.issues, *owner.issues, *task.issues, *old.issues]
    related = ()
    if duplicate:
        related = duplicate.positions
        issues.append(Issue("duplicate_task", "task_id", "请逐条核实重复任务", related))
        issues.extend(i for i in duplicate.conflicts if row.position in i.related)
    for name in old.missing:
        if name not in ("responsible", "cadence"):
            issues.append(Issue("legacy_missing", f"parameters.{name}", "请补充旧计划参数"))
    if draft:
        issues.extend(draft.issues)
        for name in draft.missing:
            issues.append(Issue("draft_missing", f"draft.{name}", "请核对本稿参数缺口"))
        for diff in draft.differences:
            issues.append(Issue("parameter_changed", f"parameters.{diff.field}", "请核对双方参数"))
    return LegacyLine(row, task, old, draft, related, tuple(dict.fromkeys(issues)), _outcome(issues, old, draft))


def read_batch(catalog_id: UUID, rows: tuple[PreparedRow, ...]) -> BatchRead:
    assets = lookup_assets(rows)
    owners = assign_assets(rows, assets)
    catalog = load_catalog(catalog_id)
    evidence = capture_evidence(rows, assets, owners, catalog)
    parameters = {row.position: assess_legacy(row) for row in rows}
    duplicates = find_duplicates(owners, parameters)
    by_position = {pos: group for group in duplicates for pos in group.positions}
    indexes = {}
    grouped = defaultdict(list)
    unassigned, issues = [], []
    outcomes, risks = Counter(), Counter()
    external = {}
    for owner in owners:
        asset, row = owner.asset, owner.row
        pos = row.position
        task = match_task(row, catalog)
        old = parameters[pos]
        draft = None
        if asset and task.allow_draft:
            if asset.id not in indexes:
                readiness = asset_plan_readiness._read_once(asset.id)
                indexes[asset.id] = index_draft(catalog.approved, readiness)
            draft = compare_draft(indexes[asset.id], task, old)
            for category in draft.external:
                external[asset.id, draft.plan_item_id, category] = None
        line = _line(owner, task, old, draft, by_position.get(pos))
        (grouped[asset] if asset else unassigned).append(line)
        issues.extend((pos, issue) for issue in line.issues)
        outcomes[line.outcome] += 1
        risks.update({i.code for i in line.issues})

    groups = tuple(AssetGroup(asset, _header(indexes.get(asset.id)), tuple(lines))
                   for asset, lines in grouped.items())
    counts = Counts(len(rows), tuple((k, outcomes[k]) for k in OUTCOMES), tuple(sorted(risks.items())), len(duplicates))
    report = LegacyPlanReport(catalog_id, catalog.approved, catalog.problem, groups, tuple(unassigned),
                              duplicates, counts, tuple(external), tuple(issues))
    return BatchRead(report, owners, catalog, {key: index.report for key, index in indexes.items()}, evidence)


def preflight_legacy_plans(*, catalog_id: UUID, rows: tuple[LegacyPlanRow, ...]) -> LegacyPlanReport:
    """Freeze the input once, including when the complete database read must be retried."""
    return consistent_batch(catalog_id, prepare_rows(catalog_id, rows), read_batch)
