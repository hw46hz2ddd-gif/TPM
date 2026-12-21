"""Match the verified current dependencies, never old template or simulation rows."""

from dataclasses import dataclass
from datetime import datetime

from .activation_current import Current
from .activation_items import Gap
from .calendar_input import Prepared


@dataclass(frozen=True)
class TrialItem:
    gap: Gap
    ref: str | None
    first_due: datetime | None
    blockers: tuple[str, ...]
    maintenance_calendar: bool
    notice: str


def select_items(current: Current, data: Prepared) -> tuple[TrialItem, ...]:
    header = data.header
    reconfirm = {g.item_id for g in current.gaps if g.code == "reconfirm"}
    items = []
    for gap in current.gaps:
        if gap.kind != "external" or gap.code != "calendar":
            continue
        values = dict(gap.values)
        ref = values.get("calendar")
        due = values.get("first_due")
        blockers = []
        if gap.item_id in reconfirm:
            blockers.append("reconfirm")
        if not header.valid:
            blockers.append("invalid_header")
        if not ref or not ref.strip():
            blockers.append("missing_ref")
        elif header.ref and ref.strip() != header.ref:
            blockers.append("ref_mismatch")
        if due is None:
            blockers.append("missing_due")
        notice = ""
        if header.valid and ref and ref.strip() == header.ref:
            version = f"{header.ref} 第 {header.version} 版"
            notice = f"候选 {version}，计划未指定版本" if blockers else f"按 {version}试核，计划未指定版本"
        rule = values.get("underlying") if gap.rule == "manufacturer" else gap.rule
        maintenance = gap.role == "maintenance" and rule in ("calendar", "dual")
        items.append(TrialItem(gap, ref, due, tuple(blockers), maintenance, notice))
    return tuple(items)
