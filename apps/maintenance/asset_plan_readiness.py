"""Read the latest selection without loading comparison drafts or changing evidence."""

from uuid import UUID

from django.core.exceptions import ValidationError

from . import asset_maintenance_exemption, asset_plan_inspections, asset_plan_triggers, inspection_history, read_evidence
from .asset_plan_history import AssetRef, _require_asset, _versions
from .exemption_history import load_chain
from .readiness_consistency import consistent_read
from .readiness_results import Problem, ReadinessReport, summarize_plan
from .trigger_history import capture


def _unverified(asset: AssetRef, draft_number: int, code: str) -> ReadinessReport:
    area = "draft" if code == "plan_inconsistent" else "review"
    return ReadinessReport(
        asset, state="无法核实", maintenance="无法核实", operator="无法核实", inspection_state="无法核实",
        draft_number=draft_number, problems=(Problem(area, code, draft_number if area == "draft" else None),),
    )


def _read_once(asset_id: UUID) -> ReadinessReport:
    asset = _require_asset(asset_id)
    version = _versions(asset.id).first()
    if (evidence := read_evidence.current.get()) is not None:
        identity = (version.pk, version.number, version.catalog_id, version.review_id) if version else (None,) * 4
        evidence.drafts.append((asset, *identity))
    if version is None:
        return ReadinessReport(asset, state="draft_required")

    try:
        captured = capture(version)
        triggers, rows = asset_plan_triggers._read(asset, version, True, captured)
        exemption = asset_maintenance_exemption._assess(
            asset, version, True, load_chain(asset, version), captured[0]
        )
        inspection_sources = inspection_history.capture(version)
        if captured[0] != inspection_sources[0]:
            raise ValidationError("复核版本不一致。", code="review_inconsistent")
        inspections = asset_plan_inspections._current(asset, version, inspection_sources)
        return summarize_plan(triggers, exemption, tuple(row.pk for row in rows), inspections=inspections)
    except ValidationError as exc:
        if getattr(exc, "code", None) not in ("plan_inconsistent", "review_inconsistent"):
            raise
        return _unverified(asset, version.number, exc.code)


def read_plan_readiness(asset_id: UUID) -> ReadinessReport:
    return consistent_read(asset_id, _read_once)
