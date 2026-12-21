"""A reference comparison never grants permission or changes the draft verdict."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from .activation_baseline import Baseline
from .activation_current import Current, assess_current
from .activation_fields import Business, Cell, Delta, compare_fields
from .asset_plan_readiness import DraftFacts
from .checklist_catalog import task_key
from .simulation_snapshot import Snapshot


@dataclass(frozen=True)
class Simulation:
    number: int | None
    draft_number: int | None
    state: str
    submitted_at: datetime | None
    decided_at: datetime | None
    note: str
    notice: str
    source: str
    snapshot: Snapshot | None
    templates: tuple[tuple[UUID, int, int | None], ...]


@dataclass(frozen=True)
class Comparison:
    extent: str
    message: str
    business: Business
    provenance: tuple[Delta, ...]


@dataclass(frozen=True)
class GapReport:
    current: Current
    simulation: Simulation
    comparison: Comparison
    formal: tuple[str, ...] = ("批准人身份与权限尚未核验", "正式审批决定及审计尚未核验",
                               "与现行生效版的并发替换尚未核验", "未结任务占用尚未核验")
    scope: str = "正式审批、权限、审计尚未核验。仅供补资料，未批准、未生效、不可派工。"


def _simulation(current, baseline):
    summary = baseline.summary
    notice = baseline.notice
    if summary and summary.state == "pending":
        if current.replacements:
            notice += "。先按原流程有理由退回，再重选建稿"
    elif summary:
        notice += "。不可原样重送"
    return Simulation(summary.key.number if summary else None, summary.draft_number if summary else None,
                      baseline.state, summary.submitted_at if summary else None,
                      summary.decided_at if summary else None, summary.note if summary else "",
                      notice, baseline.source, baseline.snapshot, baseline.templates)


def _provenance(current, baseline, business):
    old, new = baseline.snapshot.header, current.header
    for path, label in (("asset_code", "设备号"), ("name", "设备名称")):
        a, b = getattr(old.asset, path), getattr(new.asset, path)
        if a != b:
            yield Delta("", path, label, Cell(a), Cell(b))
    for path, label in (("plan_id", "计划标识"), ("version_id", "稿标识"), ("draft_number", "稿号"),
                        ("catalog_id", "目录标识"), ("round_no", "目录批准轮次"), ("review_number", "适用性复核"),
                        ("config_number", "维护批"), ("inspection_number", "点检批"), ("exemption_number", "豁免记录")):
        a, b = getattr(old, path), getattr(new, path)
        if a != b:
            yield Delta("", path, label, Cell(a), Cell(b, "无法核实" if b is None else "已填"), b is not None)
    for template, version, active in baseline.templates:
        if version != active:
            yield Delta("", "current_number", "原模板现行版", Cell((template, version)),
                        Cell((template, active), "无法核实" if active is None else "已填"), active is not None)
    if not business.pairs:
        return
    frozen = {r.task_key: r for r in baseline.snapshot.rows}
    for row in current.rows:
        item = row.item
        key = task_key(item.source.source.item.task_id)
        before = frozen.get(key)
        if not before:
            continue
        left = old.draft_number, before.source.source.item.responsible
        right = new.draft_number, item.source.source.item.responsible
        for path, label, a, b in (
            ("template_id", "选定模板", before.source.template_id, item.source.template_id),
            ("template_number", "选定模板版本", before.source.number, item.source.number),
            ("origin", "判断来源", (*left, before.judgment.origin.number),
             (*right, item.origin.number if item.origin else None)),
            ("batch", "配置来源", (*left, before.config.number if before.config else None),
             (*right, row.last_number)),
        ):
            if a != b:
                unknown = path == "batch" and row.state == "unverified"
                yield Delta(key, path, label, Cell(a), Cell(b, "无法核实" if unknown else "已填"), not unknown)


def _scope(current, baseline, business):
    if not baseline.snapshot:
        if baseline.state == "未模拟送审":
            return "无历史", "未模拟送审"
        return "无法对照", baseline.source or baseline.state
    if business.issues:
        return "无法对照", business.issues[0]
    if baseline.source != "已核实":
        return "部分可比", "部分可比，历史来源无法核实"
    if not business.complete or current.problems:
        return "部分可比", "部分可比，请逐项核对资料状态和可比字段"
    if business.changes:
        return "完整", "当前内容已变化"
    return "完整", "无业务字段变化"


def build_report(facts: DraftFacts, baseline: Baseline) -> GapReport:
    current = assess_current(facts)
    asset_id = current.header.asset.id
    if ((baseline.summary and baseline.summary.key.asset_id != asset_id)
            or (baseline.snapshot and baseline.snapshot.header.asset.id != asset_id)):
        baseline = Baseline("最近轮次无法核实", "停写并人工核查设备归属")
    business = compare_fields(facts, baseline)
    extent, message = _scope(current, baseline, business)
    provenance = tuple(_provenance(current, baseline, business)) if baseline.snapshot else ()
    return GapReport(current, _simulation(current, baseline), Comparison(extent, message, business, provenance))
