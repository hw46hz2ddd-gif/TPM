"""Build an immutable projection of just the supplied evidence."""

from dataclasses import dataclass

from .activation_current import Current
from .asset_plan_activation_gaps import GapReport
from .calendar_coverage import Coverage
from .calendar_input import Header, Issue
from .roster_calendar import Comparison, compare_days
from .roster_coverage import RosterCoverage
from .roster_items import ShiftItem, select_shifts
from .roster_match import Match, match_shift


@dataclass(frozen=True)
class Line:
    item: ShiftItem
    match: Match | None
    days: Comparison
    message: str
    advice: str


@dataclass(frozen=True)
class RosterReport:
    coverage: RosterCoverage
    calendar_header: Header | None
    calendar_issues: tuple[Issue, ...]
    current: Current
    formal: tuple[str, ...]
    scope: str
    selection_state: str
    lines: tuple[Line, ...]
    notice: str


_BLOCKERS = {
    "invalid_header": "候选班表表头无效，请按字段补正",
    "missing_due": "请补充带时区的首期时点",
    "conversion_failed": "首期无法可靠换算，请核实时区和日期范围",
    "outside": "首期超出声明日期，请补充覆盖",
    "missing_ref": "请补充计划班次引用",
    "reconfirm": "适用性判断已变化，请重新确认参数",
}
_SCOPE = {
    "no_draft": "尚未建稿，仅列候选资料",
    "none": "当前稿没有适用的每班项目",
    "unselected": "尚未选择实际触发规则或厂家底层规则",
    "pending": "尚有项目待判断，请核对适用性",
    "unknown": "当前稿资料受损，每班项目范围无法核实",
    "reselect": "须重选模板，原稿仅供参考",
    "partial": "仅核对当前可核实的每班明细",
    "selected": "按当前稿每班明细逐项列示",
}
_RELATIONS = {"start": "开始", "inside": "班内", "end": "结束"}


def _line(item, coverage, calendar):
    zone = coverage.timed.data.header.zone
    if item.blockers:
        days = compare_days(item, zone, None, calendar)
        return Line(item, None, days, "未试核", "。".join(_BLOCKERS[k] for k in item.blockers))

    match = match_shift(coverage, item.ref, item.due.instant)
    days = compare_days(item, zone, match.day, calendar)
    due = item.due
    time = f"首期 {due.original_iso} → {due.local.isoformat()}"
    if due.day_delta:
        time += f"（跨日 {due.day_delta:+d} 天）"
    basis = f"执行依据原文“{item.shift_basis}”" if item.shift_basis else "请补班内执行依据"
    parts = [item.notice, time, f"计划引用 {item.ref}，{basis}，请人工核对"]
    for fact in match.facts:
        row = coverage.timed.data.rows[fact.position - 1]
        source = f"输入位置 {fact.position}"
        if row.number:
            try:
                source += f"，原行 {row.number}"
            except ValueError:
                # Keep the exact integer on the row even above Python's decimal limit.
                source += "，原行号见原始记录"
        parts.append(f"{fact.ref} 班{_RELATIONS[fact.relation]}（{source}）")
    if match.day:
        parts.append(f"{item.ref} 班归属日 {match.day}，{match.basis}")
    return Line(item, match, days, "。".join(parts), f"{match.advice}。{days.advice}")


def build_roster_report(coverage: RosterCoverage, gaps: GapReport, calendar: Coverage | None) -> RosterReport:
    header = coverage.timed.data.header
    selection = select_shifts(gaps.current, header)
    lines = tuple(_line(item, coverage, calendar) for item in selection.items)
    notice = (f"候选班表 {header.ref or '标识待补'} 第 {header.version or '待补'} 版，计划未指定班表版本。"
              f"适用性仍待人工核实。{_SCOPE[selection.state]}。")
    calendar_header, issues = None, ()
    if calendar is not None:
        calendar_header = calendar.data.header
        issues = tuple(i for i in calendar.data.issues if i.position is None)
        notice += (f"候选日历 {calendar_header.ref or '引用待补'} 第 {calendar_header.version or '待补'} 版，"
                   "计划未指定日历版本。")
    else:
        notice += "未提供候选日历。"
    return RosterReport(coverage, calendar_header, issues, gaps.current, gaps.formal, gaps.scope,
                        selection.state, lines, notice)
