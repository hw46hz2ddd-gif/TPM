"""Assess the latest draft independently of any simulated review."""

from dataclasses import dataclass, replace
from uuid import UUID

from .activation_items import Gap, item_gaps
from .applicability_results import Status
from .asset_plan_history import AssetRef
from .asset_plan_readiness import DraftFacts
from .readiness_results import ExemptionView, Problem, ReadinessRow, TemplateRef, template_refs


@dataclass(frozen=True)
class Header:
    asset: AssetRef
    plan_id: int | None
    version_id: int | None
    draft_number: int | None
    catalog_id: UUID | None
    round_no: int | None
    templates: tuple[TemplateRef, ...]
    review_number: int | None
    config_number: int | None
    inspection_number: int | None
    exemption_number: int | None


@dataclass(frozen=True)
class Reselection:
    template: TemplateRef
    positions: tuple[int, ...]
    why: str = "所选模板已有新生效版"
    next_step: str = "重选模板、另建稿并重新判断"


@dataclass(frozen=True)
class Diagnosis:
    area: str
    code: str
    number: int | None
    position: int | None
    why: str
    next_step: str = "先人工核查原记录、归属和证据，不能沿用未知值"


@dataclass(frozen=True)
class Current:
    header: Header
    state: str
    rows: tuple[ReadinessRow, ...]
    exemption: ExemptionView | None
    gaps: tuple[Gap, ...]
    counts: tuple[int | None, int | None, int | None]
    coverage: str
    problems: tuple[Diagnosis, ...] = ()
    replacements: tuple[Reselection, ...] = ()
    reference: tuple[Gap, ...] = ()


def _diagnose(problem: Problem) -> Diagnosis:
    areas = {"draft": "勾选稿来源", "review": "共用适用性复核", "configuration": "维护配置",
             "inspection": "点检配置", "exemption": "维护豁免"}
    why = ("当前维护依据与当前豁免冲突" if problem.code == "maintenance_conflict"
           else f"{areas[problem.area]}无法核实")
    return Diagnosis(problem.area, problem.code, problem.number, problem.position, why)


def _device_gap(facts: DraftFacts) -> Gap | None:
    view, result = facts.report.exemption, facts.exemption
    if not view or not view.action:
        return None
    excluded = tuple(item.source.source.item.task_id for item in result.excluded)
    values = (("excluded", excluded),)
    again = view.action == "reconfirm"
    if again:
        values += (("reason", result.latest.reason), ("reference", result.latest.reference))
    return Gap(code=view.action, status="待重确认" if again else "未记录" if not result.latest else "已撤回",
               missing=("reason", "reference", "excluded"), values=values, batch=facts.report.exemption_number,
               why="维护排除依据已变化" if again else "无适用维护项且缺少本稿维护豁免",
               next_step="重新确认维护豁免" if again else "记录维护豁免",
               materials="本稿豁免理由、依据和所覆盖的维护排除判断")


def _counts(report, gaps):
    rows = report.rows
    internal = sum(g.kind == "internal" for g in gaps)
    external = len(gaps) - internal
    involved = len({g.item_id for g in gaps if g.item_id is not None})
    # No verified applicable row means a damaged side could hide the entire external list.
    unknown = any(r.state == "unverified" for r in rows)
    verified = any(r.item.status == Status.APPLICABLE and r.state != "unverified" for r in rows)
    if unknown and not verified:
        return internal or None, None, involved or None
    if report.exemption.state == "damaged" and report.maintenance_basis == "exemption" and not verified:
        internal = internal or None
    return internal, external, involved


def assess_current(facts: DraftFacts) -> Current:
    r = facts.report
    header = Header(r.asset, facts.plan_id, facts.version_id, r.draft_number, r.catalog_id, r.round_no,
                    r.templates, r.review_number, r.config_number, r.inspection_number, r.exemption_number)
    if r.state == "draft_required":
        create = Gap(code="create_draft", status="尚未建稿", missing=("draft",),
                     why="没有可检查的勾选稿", next_step="建立设备计划稿", materials="适用模板及勾选项目")
        return Current(header, "尚未建稿", (), None, (create,), (1, None, None), "不适用")

    problems = list(r.problems)
    if facts.exemption and facts.exemption.current and facts.exemption.applicable:
        problems.append(Problem("exemption", "maintenance_conflict", r.exemption_number))
    issues = tuple(map(_diagnose, problems))
    selection = facts.selection
    if not r.rows and selection:
        header = replace(header, catalog_id=selection.summary.catalog_id, round_no=selection.summary.round_no,
                         templates=template_refs(selection))
    positions = {}
    if selection:
        for pos, source in enumerate(selection.items, 1):
            positions.setdefault((source.template_id, source.number), []).append(pos)
    replacements = tuple(
        Reselection(t, tuple(positions.get((t.template_id, t.number), ())))
        for t in dict.fromkeys(header.templates) if t.number != t.current_number
    )
    if not r.rows:
        return Current(header, "无法核实", (), None, (), (None, None, None), "无法核实", issues, replacements)

    actions = {c.plan_item_id: c.action for c in facts.last}
    unique = {}
    device = _device_gap(facts)
    if device:
        unique[(None, device.code)] = device
    for row in r.rows:
        for g in item_gaps(row, actions.get(row.item.plan_item_id)):
            key = (g.item_id, g.code, g.field) if g.kind == "internal" else (g.item_id, g.code)
            unique.setdefault(key, g)
    gaps = tuple(unique.values())
    if replacements:
        reference = tuple(replace(g, next_step="原稿参考") for g in gaps if g.kind == "external")
        return Current(header, "无法核实" if issues else "须重选", r.rows, r.exemption, (),
                       (None, None, None), "原稿参考", issues, replacements, reference)

    counts = _counts(r, gaps)
    state = ("无法核实" if issues else "仍需补录" if counts[0] else
             "外部依据待核" if counts[1] else "本稿未发现资料缺口")
    return Current(header, state, r.rows, r.exemption, gaps, counts, "仅统计已核实部分" if issues else "完整", issues)
