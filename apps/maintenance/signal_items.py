"""Select verified external signal requirements from one current activation report."""

from collections import defaultdict
from dataclasses import dataclass

from apps.assets.models import normalize_asset_code

from .activation_current import Current
from .activation_items import Gap
from .applicability_results import Status
from .checklist_catalog import ChecklistCadence, task_key
from .signal_catalog import SignalKey
from .signal_input import clean


@dataclass(frozen=True)
class SignalItem:
    gap: Gap
    dependencies: tuple[Gap, ...]
    key: SignalKey | None
    owner_key: str
    missing: tuple[str, ...]
    reconfirm: bool
    asset_valid: bool


@dataclass(frozen=True)
class Selection:
    items: tuple[SignalItem, ...]
    scope: str
    pending: bool
    total: int | None


def _signal_item(gap, dependencies, asset):
    values = dict(gap.values)
    source, signal = clean(values.get("source")), clean(values.get("signal"))
    key = (normalize_asset_code(asset), source, signal) if asset and source and signal else None
    missing = tuple(g.field for g in dependencies
                    if g.code == "missing" and g.field in ("source", "signal", "condition", "reset"))
    return SignalItem(gap, tuple(dependencies), key, task_key(gap.task_id), missing,
                      any(g.code == "reconfirm" for g in dependencies), asset is not None)


def select_signals(current: Current) -> Selection:
    if current.state == "尚未建稿":
        return Selection((), "no_draft", False, None)
    if not current.rows or any(p.area in ("draft", "review") for p in current.problems):
        return Selection((), "unknown", False, None)
    if current.replacements:
        return Selection((), "reselect", False, None)

    dependencies = defaultdict(list)
    pending_ids = set()
    signals = []
    for gap in current.gaps:
        dependencies[gap.item_id, gap.position].append(gap)
        if gap.kind == "external" and gap.code == "signal":
            signals.append(gap)
        if gap.code == "judgment" or (gap.code == "missing" and gap.field in ("rule", "underlying")):
            pending_ids.add(gap.item_id)

    asset = clean(current.header.asset.asset_code)
    items = tuple(_signal_item(gap, dependencies[gap.item_id, gap.position], asset)
                  for gap in sorted(signals, key=lambda g: g.position))
    hidden = any(row.item.status != Status.EXCLUDED
                 and row.item.source.source.item.cadence == ChecklistCadence.OTHER
                 and (row.state == "unverified" or row.item.plan_item_id in pending_ids)
                 for row in current.rows)
    return Selection(items, "partial" if current.problems else "known", bool(pending_ids),
                     None if hidden else len(items))
