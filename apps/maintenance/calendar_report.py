"""Project a candidate onto current plan evidence without changing any formal checks."""

from dataclasses import dataclass

from .activation_current import Current
from .asset_plan_activation_gaps import GapReport
from .calendar_coverage import Coverage, summarize
from .calendar_dates import FirstDay, WorkdayHint, locate, next_workday
from .calendar_input import Prepared
from .calendar_items import TrialItem, select_items


@dataclass(frozen=True)
class TrialLine:
    item: TrialItem
    first: FirstDay | None
    hint: WorkdayHint | None
    message: str
    advice: str


@dataclass(frozen=True)
class CalendarReport:
    coverage: Coverage
    current: Current
    formal: tuple[str, ...]
    scope: str
    lines: tuple[TrialLine, ...]


_BLOCKERS = {
    "missing_ref": "请补充计划日历引用",
    "missing_due": "请补充带时区的首期时点",
    "invalid_header": "请补正候选日历表头",
    "ref_mismatch": "请提供与计划引用相符的版本",
    "reconfirm": "请按最新适用性判断重新确认原参数",
}
_STATES = {
    "outside": ("首期超出覆盖期", "请提供覆盖首期的清单"),
    "missing": ("首期缺日", "请补充首期当日记录"),
    "duplicate": ("首期重复待核", "请核对同日重复来源"),
    "insufficient": ("首期资料不足", "请补正当日资料和依据"),
    "conflict": ("首期冲突", "请澄清相互矛盾的记录"),
}


def _describe(first, hint):
    day = first.day
    if day.state != "usable":
        return _STATES[day.state]
    message = "首期有记录，" + ("工作" if day.work else "休息")
    if hint is None:
        return message, "逐日资料仅供参考，正式日历仍待核"
    if hint.target:
        return message, f"按本版日历，下一个工作日为 {hint.target.day}，仅供参考"
    if hint.blocked:
        return message, f"{hint.reason}（{hint.blocked.day}）"
    return message, f"无法确定下一工作日，{hint.reason}"


def _line(item, coverage):
    if item.blockers:
        message = "未试核"
        if "ref_mismatch" in item.blockers:
            message += f"，计划引用 {item.ref} 与候选引用 {coverage.data.header.ref} 不符"
        return TrialLine(item, None, None, message, "。".join(_BLOCKERS[b] for b in item.blockers))

    first = locate(coverage, item.first_due)
    if first.day is None:
        return TrialLine(item, first, None, "首期日期无法确定", first.reason)
    hint = next_workday(coverage, first) if item.maintenance_calendar else None
    message, advice = _describe(first, hint)
    if first.day_delta:
        message = f"跨日（{first.day_delta:+d} 天），{message}"
    if item.gap.rule == "shift" or dict(item.gap.values).get("underlying") == "shift":
        advice += "。仅核对自然日，排班和跨夜归属仍待核"
    return TrialLine(item, first, hint, message, advice)


def build_calendar_report(data: Prepared, gaps: GapReport) -> CalendarReport:
    coverage = summarize(data)
    lines = tuple(_line(item, coverage) for item in select_items(gaps.current, data))
    return CalendarReport(coverage, gaps.current, gaps.formal, gaps.scope, lines)
