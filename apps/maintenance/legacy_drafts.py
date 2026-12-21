"""Project a verified latest draft onto matching legacy tasks, never the reverse."""

from dataclasses import dataclass

from .applicability_results import Status
from .asset_plan_selection import ApprovedCatalog
from .checklist_catalog import ChecklistResponsible, task_key
from .legacy_catalog import TaskMatch
from .legacy_rows import Issue
from .legacy_rules import Difference, LegacyParameters, compare_parameters, draft_parameters
from .readiness_results import ReadinessReport, ReadinessRow


@dataclass(frozen=True)
class DraftLine:
    state: str
    plan_item_id: int | None = None
    position: int | None = None
    origin_number: int | None = None
    config_state: str | None = None
    last_number: int | None = None
    values: tuple[tuple[str, object], ...] = ()
    missing: tuple[str, ...] = ()
    differences: tuple[Difference, ...] = ()
    external: tuple[str, ...] = ()
    issues: tuple[Issue, ...] = ()


@dataclass(frozen=True)
class DraftIndex:
    report: ReadinessReport
    blocked: DraftLine | None
    by_id: dict[int, ReadinessRow]
    by_key: dict[str, int]


def _stop(state, code):
    return DraftLine(state, issues=(Issue(code, "draft", state),))


UNVERIFIED = _stop("本稿无法核实", "draft_inconsistent")
REPLACED = _stop("本稿须重选", "template_replaced")


def index_draft(catalog: ApprovedCatalog, report: ReadinessReport) -> DraftIndex:
    def block(line):
        return DraftIndex(report, line, {}, {})

    if report.state == "draft_required":
        return block(_stop("尚未建稿", "draft_required"))
    if not report.catalog_id or any(p.area in ("draft", "review") for p in report.problems):
        return block(UNVERIFIED)
    if report.catalog_id != catalog.id:
        return block(_stop("目录版本待核", "catalog_changed"))
    if report.round_no != catalog.round_no or not report.rows:
        return block(UNVERIFIED)

    by_id, by_key = {}, {}
    for row in report.rows:
        source = row.item.source.source
        key = task_key(source.item.task_id)
        if (not row.item.source.selected or source.version.id != catalog.id
                or source.version.identity != catalog.identity or source.id in by_id or key in by_key):
            return block(UNVERIFIED)
        by_id[source.id] = row
        by_key[key] = source.id
    return DraftIndex(report, None, by_id, by_key)


def compare_draft(index: DraftIndex, task: TaskMatch, old: LegacyParameters) -> DraftLine | None:
    if not task.allow_draft:
        return None
    if index.blocked:
        return index.blocked
    target = task.target
    report = index.report
    row = index.by_id.get(target.id)
    if row and row.item.source.source != target:
        return UNVERIFIED
    if not row and task_key(target.item.task_id) in index.by_key:
        return UNVERIFIED

    maintenance = target.item.responsible == ChecklistResponsible.MAINTENANCE
    area = "configuration" if maintenance else "inspection"
    issues = []
    affected = row and row.item.status == Status.APPLICABLE and (
        row.state == "unverified" or any(
            p.area == area and p.position in (None, row.position) for p in report.problems
        )
    )
    if affected:
        issues.append(Issue("config_inconsistent", area, "本项配置无法核实"))
    if maintenance and any(p.area == "exemption" for p in report.problems):
        issues.append(Issue("exemption_inconsistent", "exemption", "维护豁免无法核实"))
    if any(t.number != t.current_number for t in report.templates):
        return UNVERIFIED if issues else REPLACED
    if maintenance and report.exemption and report.exemption.state == "recorded":
        issues.append(Issue("exemption_conflict", "exemption", "旧维护记录与本稿豁免待核"))
    if not row:
        issues.append(Issue("not_selected", "draft", "请核实是否漏选"))
        return DraftLine("本稿未勾选", issues=tuple(issues))

    item = row.item
    origin = item.origin.number if item.origin else None
    if item.status == Status.EXCLUDED:
        issues.append(Issue("excluded", "draft", "已排除，请核对旧资料"))
        return DraftLine("已排除", item.plan_item_id, row.position, origin, issues=tuple(issues))
    if item.status == Status.PENDING:
        issues.append(Issue("pending", "draft", "请确认适用性"))
        return DraftLine("待判断", item.plan_item_id, row.position, origin, issues=tuple(issues))
    if affected:
        return DraftLine("适用", item.plan_item_id, row.position, origin, "unverified", issues=tuple(issues))
    if row.state == "reconfirm_required":
        issues.append(Issue("reconfirm_required", area, "保留的配置待重确认"))
    differences = compare_parameters(old, draft_parameters(row)) if task.allow_period else ()
    return DraftLine("适用", item.plan_item_id, row.position, origin, row.state, row.last_number,
                     row.values, row.missing, differences, row.external, tuple(issues))
