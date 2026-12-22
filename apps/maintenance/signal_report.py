"""Summarize candidate evidence without changing the formal assessment."""

from dataclasses import dataclass

from .activation_comparison import GapReport
from .signal_catalog import Catalog
from .signal_compare import FieldEvidence, Finding, SignalResult, compare_signal
from .signal_items import Selection, select_signals


_QUALITY = {
    1: "表头无效",
    2: "未提供信号记录",
    3: "存在需核实的资料",
    4: "仅有提示",
    5: "已提供记录未发现异常",
}
_CONCLUSIONS = {
    1: "当前资料无法核实",
    2: "须重选模板",
    3: "尚未建立计划稿",
    4: "候选清单表头无效",
    5: "仅完成部分核对",
    6: "仍有项目待判断",
    7: "存在待澄清问题",
    8: "无相关信号项目",
    9: "规则相符，部分或全部任务归属未明确",
    10: "本次任务规则全部相符",
}


@dataclass(frozen=True)
class IssueEntry:
    item_id: int
    findings: tuple[Finding, ...]
    differences: tuple[FieldEvidence, ...]

    @property
    def advice(self) -> tuple[str, ...]:
        steps = dict.fromkeys(f.advice for f in self.findings)
        covered = {p for f in self.findings for p in f.positions}
        for field in self.differences:
            if field.position not in covered:
                label = "触发条件" if field.field == "condition" else "复位依据"
                steps[f"确认未标规则的任务归属并核实{label}原文"] = None
        return tuple(steps)

    @property
    def positions(self) -> tuple[int, ...]:
        positions = {p for f in self.findings for p in f.positions}
        positions.update(field.position for field in self.differences)
        return tuple(sorted(positions))


@dataclass(frozen=True)
class SignalIssue:
    code: str
    entries: tuple[IssueEntry, ...]

    @property
    def item_ids(self) -> tuple[int, ...]:
        return tuple(entry.item_id for entry in self.entries)

    @property
    def count(self) -> int:
        return len(self.entries)

    @property
    def positions(self) -> tuple[int, ...]:
        return tuple(sorted({p for entry in self.entries for p in entry.positions}))


def _issues(items):
    grouped = {}
    for result in items:
        findings = {}
        differences = {}
        for finding in result.findings:
            findings.setdefault(finding.code, []).append(finding)
        # Untagged fragments can show a difference without establishing a
        # direct or unique rule. Never promote them to a rank 3 or 11 finding.
        for field in result.fields:
            if field.field in ("condition", "reset") and field.state == "different":
                differences.setdefault(field.field + "_difference", []).append(field)
        for code in {**findings, **differences}:
            identity = result.item.gap.item_id
            entry = IssueEntry(identity, tuple(findings.get(code, ())), tuple(differences.get(code, ())))
            grouped.setdefault(code, {})[identity] = entry
    return tuple(SignalIssue(code, tuple(entries.values())) for code, entries in grouped.items())


@dataclass(frozen=True)
class SignalReport:
    catalog: Catalog
    gaps: GapReport
    selection: Selection
    items: tuple[SignalResult, ...]
    counts: tuple[int, int, int, int]
    issues: tuple[SignalIssue, ...]
    rank: int
    conclusion: str

    @property
    def affected(self) -> tuple[int, int, int]:
        counts = {issue.code: issue.count for issue in self.issues}
        return counts.get("conflict", 0), counts.get("interference", 0), counts.get("ambiguity", 0)

    @property
    def blind_impacts(self) -> tuple[tuple[int, tuple[int, ...]], ...]:
        impacted = {row.position: [] for row in self.catalog.prepared.rows
                    if row.asset_key is None and row.source is None and row.signal is None}
        for issue in self.issues:
            if issue.code == "interference":
                for entry in issue.entries:
                    for position in entry.positions:
                        if position in impacted:
                            impacted[position].append(entry.item_id)
        return tuple((p, tuple(ids)) for p, ids in impacted.items())

    @property
    def quality_conclusion(self) -> str:
        return _QUALITY[self.catalog.quality]


def _overall(catalog, selection, counts):
    if selection.scope == "unknown":
        return 1
    if selection.scope == "reselect":
        return 2
    if selection.scope == "no_draft":
        return 3
    if not catalog.prepared.header.valid:
        return 4
    if selection.scope == "partial" or any(not item.asset_valid for item in selection.items):
        return 5
    if selection.pending:
        return 6
    if counts[2] or counts[3]:
        return 7
    if selection.total == 0:
        return 8
    return 9 if counts[1] else 10


def build_signal_report(catalog: Catalog, gaps: GapReport) -> SignalReport:
    selection = select_signals(gaps.current)
    items = tuple(compare_signal(item, catalog) for item in selection.items)
    ranks = {result.item.gap.item_id: result.rank for result in items}.values()
    counts = (sum(r == 13 for r in ranks), sum(r == 12 for r in ranks),
              sum(2 <= r <= 11 for r in ranks), sum(r == 1 for r in ranks))
    rank = _overall(catalog, selection, counts)
    return SignalReport(catalog, gaps, selection, items, counts, _issues(items), rank, _CONCLUSIONS[rank])
