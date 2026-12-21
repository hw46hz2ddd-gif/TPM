"""Match only verified schedule dependencies of the current draft."""

from collections import defaultdict
from dataclasses import dataclass

from .activation_current import Current
from .activation_items import Gap
from .roster_input import RosterHeader
from .roster_time import Due, locate_due


@dataclass(frozen=True)
class ShiftItem:
    schedule: Gap
    overnight: Gap | None
    calendar: Gap | None
    ref: str | None
    shift_basis: str | None
    calendar_ref: str | None
    due: Due
    blockers: tuple[str, ...]
    notice: str


@dataclass(frozen=True)
class Selection:
    state: str
    items: tuple[ShiftItem, ...]


def _item(header, gaps):
    schedule = gaps["schedule"]
    values = dict(schedule.values)
    ref = values.get("shift", "").strip() or None
    calendar = values.get("calendar", "").strip() or None
    due = locate_due(header, values.get("first_due"))
    blockers = list(due.blockers)
    if not ref:
        blockers.append("missing_ref")
    if "reconfirm" in gaps:
        blockers.append("reconfirm")
    identity = f"{header.ref or '标识待补'} 第 {header.version or '待补'} 版"
    notice = f"候选 {identity}" if blockers else f"按 {identity}试核"
    return ShiftItem(schedule, gaps.get("overnight"), gaps.get("calendar"), ref,
                     values.get("shift_basis"), calendar, due, tuple(blockers), notice + "，计划未指定班表版本")


def select_shifts(current: Current, header: RosterHeader) -> Selection:
    dependencies = defaultdict(dict)
    for gap in current.gaps:
        if gap.kind == "external" or gap.code == "reconfirm":
            dependencies[gap.item_id, gap.position][gap.code] = gap
    items = tuple(_item(header, deps) for deps in dependencies.values() if "schedule" in deps)
    if current.state == "尚未建稿":
        state = "no_draft"
    elif current.replacements:
        state = "reselect" if not current.problems else "unknown"
    elif current.problems:
        state = "partial" if items else "unknown"
    elif items:
        state = "selected"
    elif any(g.code == "judgment" for g in current.gaps):
        state = "pending"
    elif any(g.code == "missing" and g.field in ("rule", "underlying") for g in current.gaps):
        state = "unselected"
    else:
        state = "none"
    return Selection(state, items)
