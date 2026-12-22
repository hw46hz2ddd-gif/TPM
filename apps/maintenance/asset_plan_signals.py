"""Compare one candidate signal list with the latest draft and its formal gaps."""

from uuid import UUID

from .asset_plan_activation_gaps import read_plan_activation_gaps
from .signal_catalog import build_catalog
from .signal_input import SignalList, SignalRow, prepare_signals
from .signal_report import SignalReport, build_signal_report

__all__ = ["SignalList", "SignalRow", "SignalReport", "preflight_plan_signals"]


def preflight_plan_signals(asset_id: UUID, *, candidate: SignalList) -> SignalReport:
    catalog = build_catalog(prepare_signals(candidate))
    gaps = read_plan_activation_gaps(asset_id)
    return build_signal_report(catalog, gaps)
