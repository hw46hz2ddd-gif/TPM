"""Look up only the two labeled dates, with no scheduling implications."""

from dataclasses import dataclass
from datetime import date

from .calendar_coverage import Coverage
from .calendar_input import Row
from .roster_items import ShiftItem


@dataclass(frozen=True)
class DayEvidence:
    day: date
    state: str
    positions: tuple[int, ...]
    rows: tuple[Row, ...]
    work: bool | None
    adjusted: bool | None
    evidence: str | None
    reason: str
    advice: str


@dataclass(frozen=True)
class Comparison:
    state: str
    natural: DayEvidence | None
    attributed: DayEvidence | None
    reasons: tuple[str, ...]
    advice: str


_DAY_MESSAGES = {
    "outside": ("超出日历覆盖期", "请提供覆盖当日的日历"),
    "missing": ("缺行", "请补当日记录"),
    "duplicate": ("同日重复待核", "请核对同日各条来源"),
    "conflict": ("同日安排或依据冲突", "请澄清各条安排及调休依据"),
    "insufficient": ("当日资料不足", "请按原行提示补正安排与依据"),
}


def _evidence(calendar, day):
    result = calendar.at(day)
    positions = result.positions
    if result.state == "outside":
        # Outside entries are indexed by the calendar issues, not its usable range.
        positions = next((p.positions for p in calendar.issues
                          if p.code == "outside" and p.start == day), ())
    rows = tuple(calendar.data.rows[p - 1] for p in positions)
    if result.state != "usable":
        reason, advice = _DAY_MESSAGES[result.state]
        return DayEvidence(day, result.state, positions, rows, None, None, None, reason, advice)
    row, = rows
    reason = ("调休" if row.adjusted else "") + ("上班" if row.work else "休息")
    advice = "仅供参考，正式日历仍待核" if row.work else "当日休息，请核对班表与日历"
    return DayEvidence(day, result.state, positions, rows, row.work, row.adjusted, row.evidence, reason, advice)


def compare_days(item: ShiftItem, zone: str | None, attributed: date | None,
                 calendar: Coverage | None) -> Comparison:
    if calendar is None:
        return Comparison("not_provided", None, None, (), "未提供候选日历")
    header = calendar.data.header
    problems = {}
    if item.blockers or item.due.local is None:
        problems["item_blocked"] = "本项未试核，请先补正首期试核所需资料"
    if not header.valid:
        problems["invalid_calendar"] = "请先补正候选日历表头"
    if not item.calendar_ref:
        problems["missing_calendar"] = f"计划缺少日历引用，请补录后再与 {header.ref or '本版日历'} 对照"
    elif item.calendar_ref != header.ref:
        problems["ref_mismatch"] = f"请核对计划日历 {item.calendar_ref} 和候选日历 {header.ref or '未填'}"
    if zone != header.zone:
        problems["zone_mismatch"] = f"请核对班表时区 {zone or '未知'} 和日历时区 {header.zone or '未知'}"
    if problems:
        return Comparison("blocked", None, None, tuple(problems), "。".join(problems.values()))

    natural = _evidence(calendar, item.due.local.date())
    other = None
    advice = [f"首期自然日{natural.reason}，{natural.advice}"]
    if attributed is None:
        advice.append("班次归属日未定，请先澄清班次与归属依据")
    else:
        other = natural if attributed == natural.day else _evidence(calendar, attributed)
        advice.append(f"班次归属日{other.reason}，{other.advice}")
    return Comparison("compared", natural, other, (), "。".join(advice))
