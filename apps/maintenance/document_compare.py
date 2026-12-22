"""Compare both model references independently before ranking findings."""
from collections import defaultdict
from dataclasses import dataclass

from .document_input import clean
from .document_items import DocumentItem
from .document_lookup import Location, Side, assess_model, locate
from .document_pages import Catalog, Positions
from .document_source import Ledger


@dataclass(frozen=True)
class Finding:
    code: str
    sides: tuple[str, ...]
    positions: Positions
    reason: str
    advice: str
    position_groups: tuple[Positions, ...] = ()


@dataclass(frozen=True)
class Line:
    item: DocumentItem
    location: Location | None
    relation: str
    ledger_side: Side | None
    plan_side: Side | None
    makers: tuple[str, ...]
    primary: str
    findings: tuple[Finding, ...]


PRIORITY = (
    "blocked", "ambiguous", "conflict", "affected", "inapplicable", "different",
    "incomplete", "absent", "insufficient", "maker", "match",
)


def _merge(findings):
    grouped = defaultdict(list)
    for finding in findings:
        grouped[finding.code].append(finding)
    merged = (
        Finding(code, tuple(dict.fromkeys(side for f in group for side in f.sides)),
                tuple(sorted({p for f in group for p in f.positions})),
                "。".join(dict.fromkeys(f.reason for f in group)),
                "。".join(dict.fromkeys(f.advice for f in group)),
                tuple(sorted({f.positions for f in group if f.positions})))
        for code, group in grouped.items()
    )
    return tuple(sorted(merged, key=lambda f: (
        PRIORITY.index(f.code) if f.code in PRIORITY else len(PRIORITY), f.positions
    )))


def _model_findings(ledger_side, plan_side):
    findings = []
    for name, side in (("ledger", ledger_side), ("plan", plan_side)):
        if side is None:
            continue
        if side.state == "unknown":
            findings.append(Finding("insufficient", (name,), side.groups[0].silent,
                                    f"该页未对型号 {side.model} 表态", "请核实该型号的适用依据"))
        if side.affected:
            findings.append(Finding("affected", (name,), side.affected, f"异常声明可能影响型号 {side.model}",
                                    "请补齐定位信息、声明类型、机型列表和依据原文"))
        for claim in side.groups:
            if claim.state == "conflict":
                positions = tuple(sorted(claim.yes + claim.no))
                findings.append(Finding("conflict", (name,), positions, f"型号 {side.model} 的适用依据冲突",
                                        "请核对同一厂家该页的正反声明原文"))
        if side.state == "no":
            findings.append(Finding("inapplicable", (name,), side.groups[0].no,
                                    f"资料声明型号 {side.model} 不适用", "请核对该页完整清单或明确排除的机型"))
    return findings


def _page_findings(location, catalog, manufacturer, models):
    findings = []
    if location and not location.page and not location.possible:
        findings.append(Finding("absent", (), location.related, "未找到对应资料", "请核实文件名称、版本和页码"))
    if location and location.identity_risk:
        findings.append(Finding("affected", (), location.identity_risk, "定位不完整的记录可能改变文件归属",
                                "请核实文件名称、版本、页码及制造商"))
    if location and not location.page and location.possible:
        findings.append(Finding("affected", (), location.possible, "尚无精确命中，部分记录可能涉及该页",
                                "请补齐文件名称、版本及页码"))
    makers = []
    if location and location.page:
        page = location.page
        if page.ambiguous:
            positions = tuple(sorted(p for g in page.groups for p in g.positions))
            findings.append(Finding("ambiguous", (), positions, "文件身份有歧义", "请分别核实各厂家文件原件及出处"))
        for group in page.groups:
            for duplicate in group.duplicates:
                findings.append(Finding("duplicate", (), duplicate, "声明重复待核", "请核实原文件及重复声明"))
            for alternative in group.alternatives:
                findings.append(Finding("alternative", (), alternative, "范围一致，依据不同", "请逐项核实各出处"))
            for conflict in group.conflicts:
                if conflict.model not in models:
                    evidence = conflict.evidence
                    positions = tuple(sorted(evidence.yes + evidence.no))
                    findings.append(Finding("other_conflict", (), positions, "该页其他型号存在冲突", "请核实该页其他机型声明"))
            auxiliary = tuple(p for p in group.positions if any(
                i.field in ("source_ref", "sheet", "summary", "number", "manufacturer")
                for i in catalog.data.rows[p - 1].issues
            ))
            if auxiliary:
                findings.append(Finding("auxiliary", (), auxiliary, "资料追溯字段无效", "请按输入位置核实原表及来源字段"))
            if not manufacturer or not group.manufacturer:
                makers.append("missing")
                missing = tuple(k for k, v in (("ledger", manufacturer), ("candidate", group.manufacturer)) if not v)
                findings.append(Finding("missing_maker", missing, group.positions, "制造商名称缺失或无效",
                                        "请核实台账和文件出处的制造商名称"))
            elif manufacturer != group.manufacturer:
                makers.append("different")
                findings.append(Finding("maker", ("ledger", "candidate"), group.positions, "制造商关系待核",
                                        "请查铭牌、部件清单与文件出处，核实整机、品牌或代工关系"))
            else:
                makers.append("same")
    return tuple(makers), findings


def compare_item(item: DocumentItem, ledger: Ledger, catalog: Catalog) -> Line:
    findings = []
    if not item.reconfirm and (not item.model or not item.key):
        findings.append(Finding("incomplete", ("plan",), (), "计划引用不完整", "请补齐计划型号、文件名称、版本和页码"))
    if item.reconfirm or not catalog.data.header.valid:
        causes = []
        if item.reconfirm:
            causes.append("计划参数待重确认")
        if not catalog.data.header.valid:
            causes.append("候选清单表头无效")
        blocked = Finding("blocked", (), (), "、".join(causes), "请核实清单表头及计划参数后再试核")
        return Line(item, None, "unknown", None, None, (), "blocked", (blocked, *findings))

    model = clean(ledger.model)
    location = locate(catalog, item.key) if item.key else None
    ledger_side = assess_model(catalog, location, model) if location and model else None
    plan_side = assess_model(catalog, location, item.model) if location and item.model else None
    relation = "unknown"
    if model and item.model:
        relation = "same" if model == item.model else "different"
    if relation == "different":
        findings.append(Finding("different", ("ledger", "plan"), (), "台账与计划型号不一致", "请核对铭牌和计划引用"))
    if not model:
        findings.append(Finding("insufficient", ("ledger",), (), "台账型号不可核实", "请核实铭牌与登记型号"))
    findings.extend(_model_findings(ledger_side, plan_side))
    makers, page_findings = _page_findings(location, catalog, clean(ledger.manufacturer), (model, item.model))
    findings = _merge(findings + page_findings)
    primary = next((f.code for f in findings if f.code in PRIORITY), "match")
    return Line(item, location, relation, ledger_side, plan_side, makers, primary, findings)
