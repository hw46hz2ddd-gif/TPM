"""Assemble candidate findings and the original formal assessment for one draft."""

from dataclasses import dataclass

from .asset_plan_activation_gaps import GapReport
from .joint_evidence import collect_checks
from .joint_items import Item, build_items
from .joint_scope import Scope, select_requirements
from .joint_sources import Sections, Sources
from .joint_summary import Summary, summarize_joint

_SCOPE_RANK = {"damaged": 1, "reselect": 2, "no_draft": 3, "partial": 4, "pending": 5}
_TITLES = {
    1: "当前计划资料无法核实",
    2: "须重选模板",
    3: "尚未建立计划稿",
    4: "仅能核实部分计划范围",
    5: "仍有项目待判断",
    6: "存在待澄清问题",
    7: "所需候选资料均未提供",
    8: "部分候选资料未提供",
    9: "候选资料核对受阻",
    10: "无本阶段候选资料需求",
    11: "本次联合核对未发现差异",
}


@dataclass(frozen=True)
class JointReport:
    gaps: GapReport
    scope: Scope
    sections: Sections
    items: tuple[Item, ...]
    summary: Summary
    rank: int
    title: str
    notice: str = "仅供资料核对，正式依据仍须现场核实，未批准、未生效、不可派工"


def _rank(summary: Summary) -> int:
    detail, demand = summary.detail, summary.demand
    if detail.status != "known":
        return _SCOPE_RANK[detail.status]

    assert detail.counts is not None
    # Item outcomes also account for cross-checks blocked after both independent checks ran.
    clarify, _, partial, blocked, _ = detail.counts
    if clarify:
        return 6
    if demand.missing:
        return 7 if demand.supplied == 0 else 8
    if partial or blocked:
        return 9
    return 10 if demand.total == 0 else 11


def assemble(src: Sources, sections: Sections) -> JointReport:
    current = src.gaps.current
    scope = select_requirements(current)
    checks = collect_checks(scope, sections)
    items = build_items(scope, checks)
    summary = summarize_joint(scope, sections, items, current)
    rank = _rank(summary)
    return JointReport(src.gaps, scope, sections, items, summary, rank, _TITLES[rank])
