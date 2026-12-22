"""Assemble an immutable report from the same read's plan gaps and ledger."""
from collections import Counter
from dataclasses import dataclass

from .activation_comparison import GapReport
from .document_compare import PRIORITY, Finding, Line, compare_item
from .document_input import clean
from .document_items import Selection, select_documents
from .document_pages import Catalog
from .document_source import Ledger


@dataclass(frozen=True)
class ItemStats:
    total: int | None
    matched: int
    clarify: int
    blocked: int
    counts: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class DocumentReport:
    ledger: Ledger
    catalog: Catalog
    gaps: GapReport
    selection: Selection
    lines: tuple[Line, ...]
    quality_state: str
    overall: str
    stats: ItemStats
    index: tuple[tuple[int, Finding], ...]
    notice: str


def _quality(catalog):
    if not catalog.data.header.valid:
        return "invalid_header"
    if not catalog.quality.total:
        return "empty"
    if catalog.quality.invalid or catalog.counts.conflict_pages or catalog.counts.ambiguous_pages:
        return "review"
    if catalog.data.issues or catalog.notices:
        return "notice"
    return "clean"


def _overall(selection, catalog, ledger, stats):
    if selection.scope in ("unknown", "reselect", "no_draft"):
        return selection.scope
    if not catalog.data.header.valid:
        return "invalid_header"
    if selection.scope == "partial" or (selection.items and not clean(ledger.model)):
        return "partial"
    if selection.pending:
        return "pending"
    if stats.clarify or stats.blocked:
        return "clarify"
    return "match" if stats.matched else "none"


_QUALITY = {
    "invalid_header": "候选清单表头无效", "empty": "未提供逐页资料", "review": "存在需核实的资料",
    "notice": "仅有提示", "clean": "已提供记录未发现异常",
}
_OVERALL = {
    "unknown": "当前资料无法核实", "reselect": "须重选模板，另建稿并重新判断", "no_draft": "尚未建立计划稿",
    "invalid_header": "候选清单表头无效", "partial": "仅完成部分核对", "pending": "仍有项目待判断",
    "clarify": "存在待澄清问题", "none": "无相关厂家建议项目", "match": "本次三方核对相符",
}
_PRIMARY = {
    "blocked": "未试核", "ambiguous": "文件身份有歧义", "conflict": "适用依据冲突",
    "affected": "异常资料可能影响判断", "inapplicable": "厂家资料声明不适用", "different": "台账与计划型号不一致",
    "incomplete": "计划引用不完整", "absent": "未找到对应资料", "insufficient": "适用依据不足",
    "maker": "制造商关系待核", "match": "三方核对相符",
}
_SIDE = {"yes": "支持", "no": "不适用", "unknown": "未表态", "conflict": "适用依据冲突",
         "affected": "异常资料可能影响判断", "ambiguous": "文件身份有歧义", "absent": "未命中"}
_MISSING = {"document": "未见该文件", "revision": "有文件但未见指定版本", "page": "有该版本但未见指定页"}


def _row_source(row):
    source = f"输入位置 {row.position}"
    if row.number is not None:
        try:
            source += f"，原行 {row.number}"
        except ValueError:
            source += "，原行号按输入位置追溯"
    return source


def _sources(catalog, positions):
    return "、".join(_row_source(catalog.data.rows[p - 1]) for p in positions)


def _group_text(catalog, location, side):
    affected = set(side.affected)
    possible = {}
    for p in location.possible:
        maker = catalog.data.rows[p - 1].manufacturer
        if maker and p in affected:
            possible.setdefault(maker, []).append(p)
    for group, claim in zip(location.page.groups, side.groups, strict=True):
        pending = sorted(affected.intersection(group.positions).union(possible.get(group.manufacturer, ())))
        title = group.manufacturer or "未署名"
        if pending:
            text = f"{title}：型号“{side.model}”暂缓判断，需核实{_sources(catalog, pending)}"
            if claim.state == "conflict":
                text += "。可信声明仍有冲突"
        else:
            text = f"{title}：{_SIDE[claim.state]}"
        for label, positions in (("支持声明", claim.yes), ("排除声明", claim.no), ("未表态", claim.silent)):
            if positions:
                text += f"。{label}见{_sources(catalog, positions)}"
        yield text


def _line_text(line, ledger, catalog):
    gap = line.item.gap
    original = dict(gap.values)
    citation = " / ".join(original.get(field) or "待补" for field in ("document", "revision", "page"))
    yield f"计划位置 {gap.position} · {gap.task_id} · 计划引用 {citation} · {_PRIMARY[line.primary]}"
    relation = {"same": "一致", "different": "不一致", "unknown": "无法核实"}[line.relation]
    yield f"台账与计划　台账型号“{ledger.model}”，计划型号“{original.get('model', '')}”，{relation}"
    for title, side in (("计划与资料", line.plan_side), ("台账与资料", line.ledger_side)):
        yield f"{title}　" + (f"型号“{side.model}”{_SIDE[side.state]}" if side else "未能核对")
        if side and line.location.page and line.location.page.ambiguous:
            yield from _group_text(catalog, line.location, side)
    location = line.location
    if location:
        if location.missing and not location.possible:
            yield _MISSING[location.missing]
        exact = set()
        if location.page:
            exact.update(p for group in location.page.groups for p in group.positions)
        possible = set(location.possible)
        for pos in sorted(exact.union(possible, location.related)):
            row = catalog.data.rows[pos - 1]
            if pos in exact:
                use = "命中"
            elif pos in possible:
                use = "可能涉及"
            else:
                use = "其他版本或页，仅供追溯"
            evidence = row.raw.evidence if row.evidence else "待补"
            members = ""
            if row.models and not row.members_valid:
                members = "，机型列表 " + "、".join(
                    model or f"第 {index} 个成员无效" for index, model in enumerate(row.models, 1)
                )
            yield (f"{use}，{_row_source(row)}，{row.document or '文件待核'} / {row.revision or '版本待核'} / "
                   f"{row.page or '页码待核'}，制造商 {row.manufacturer or '待核'}{members}，依据“{evidence}”")
    for finding in line.findings:
        text = f"{finding.reason}。{finding.advice}"
        if len(finding.position_groups) > 1:
            yield text
            for index, positions in enumerate(finding.position_groups, 1):
                yield f"第 {index} 组　{_sources(catalog, positions)}"
        else:
            sources = _sources(catalog, finding.positions)
            yield text + (f"（{sources}）" if sources else "")


def _notice(ledger, catalog, gaps, lines, quality, overall, stats):
    def quantity(value):
        return "未知" if value is None else str(value)

    header = catalog.data.header
    draft = gaps.current.header.draft_number
    draft_label = f"第 {draft} 稿" if draft is not None else gaps.current.state
    q, n = catalog.quality, catalog.counts
    text = [f"设备 {ledger.asset_code} · {ledger.name} · {draft_label}，台账制造商 {ledger.manufacturer or '未登记'}",
            f"候选 {header.ref or '标识待补'} 第 {header.version or '待补'} 版，来源 {header.source or '待补'}。"
            "计划未绑定清单版本。",
            f"清单质量　{_QUALITY[quality]}。输入 {q.total} 行，可定位 {q.located} 行，必填有效 {q.valid} 行，"
            f"涉及问题 {q.affected} 行。文件名 {n.files} 个，文件版本组合 {n.versions} 个，页面引用组合 {n.pages} 个。",
            f"当前稿　{gaps.current.state}。{gaps.current.coverage}。{gaps.simulation.notice}"]
    for line in lines:
        text.extend(_line_text(line, ledger, catalog))
    internal, external, affected = map(quantity, gaps.current.counts)
    text.extend((f"{_OVERALL[overall]}。厂家项目总数 {quantity(stats.total)}，已知三方相符 {stats.matched}，"
                 f"待澄清 {stats.clarify}，未试核 {stats.blocked}。",
                 f"原稿正式缺口　内部 {internal}，外部 {external}，涉及 {affected} 项。{gaps.scope}"))
    return "\n".join(text)


def build_document_report(catalog: Catalog, gaps: GapReport, ledger: Ledger) -> DocumentReport:
    selection = select_documents(gaps.current)
    lines = tuple(compare_item(item, ledger, catalog) for item in selection.items)
    matched = sum(line.primary == "match" for line in lines)
    blocked = sum(line.primary == "blocked" for line in lines)
    counts = Counter(f.code for line in lines for f in line.findings)
    stats = ItemStats(selection.total, matched, len(lines) - matched - blocked, blocked, tuple(counts.items()))
    ranks = {code: rank for rank, code in enumerate(PRIORITY)}
    index = tuple(sorted(((line.item.gap.position, finding) for line in lines for finding in line.findings),
                         key=lambda pair: (ranks.get(pair[1].code, len(ranks)), pair[0], pair[1].positions)))
    overall = _overall(selection, catalog, ledger, stats)
    quality = _quality(catalog)
    notice = _notice(ledger, catalog, gaps, lines, quality, overall, stats)
    return DocumentReport(ledger, catalog, gaps, selection, lines, quality, overall, stats, index, notice)
