"""Read the latest selection without loading comparison drafts or changing evidence."""

from uuid import UUID

from . import asset_maintenance_exemption, asset_plan_triggers
from .asset_plan_history import _require_asset, _versions
from .exemption_history import load_chain
from .readiness_results import ReadinessReport, summarize_plan
from .trigger_history import capture


def _read_once(asset_id: UUID) -> ReadinessReport:
    asset = _require_asset(asset_id)
    version = _versions(asset.id).first()
    if version is None:
        return ReadinessReport(asset, state="draft_required")

    captured = capture(version)
    triggers, rows = asset_plan_triggers._read(asset, version, True, captured)
    exemption = asset_maintenance_exemption._assess(
        asset, version, True, load_chain(asset, version), captured[0]
    )
    return summarize_plan(triggers, exemption, tuple(row.pk for row in rows))


def read_plan_readiness(asset_id: UUID) -> ReadinessReport:
    return _read_once(asset_id)
