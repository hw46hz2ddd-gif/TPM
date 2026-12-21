"""Read the latest selection without loading comparison drafts or changing evidence."""

from dataclasses import dataclass
from uuid import UUID

from django.core.exceptions import ValidationError

from . import asset_maintenance_exemption, asset_plan_inspections, asset_plan_triggers, inspection_history, read_evidence
from .asset_plan_history import AssetRef, PlanDraft, _require_asset, _restore, _versions
from .exemption_history import load_chain
from .exemption_results import ExemptionResult
from .readiness_consistency import consistent_read
from .readiness_results import Problem, ReadinessReport, summarize_plan
from .trigger_history import capture
from .trigger_results import Change


def _unverified(asset: AssetRef, draft_number: int, code: str) -> ReadinessReport:
    area = "draft" if code == "plan_inconsistent" else "review"
    return ReadinessReport(
        asset, state="无法核实", maintenance="无法核实", operator="无法核实", inspection_state="无法核实",
        draft_number=draft_number, problems=(Problem(area, code, draft_number if area == "draft" else None),),
    )


@dataclass(frozen=True)
class DraftFacts:
    report: ReadinessReport
    plan_id: int | None = None
    version_id: int | None = None
    last: tuple[Change, ...] = ()
    exemption: ExemptionResult | None = None
    selection: PlanDraft | None = None


def _read_facts(asset_id: UUID) -> DraftFacts:
    asset = _require_asset(asset_id)
    version = _versions(asset.id).first()
    if (evidence := read_evidence.current.get()) is not None:
        identity = (version.pk, version.number, version.catalog_id, version.review_id) if version else (None,) * 4
        evidence.drafts.append((asset, *identity))
    if version is None:
        return DraftFacts(ReadinessReport(asset, state="draft_required"))

    try:
        captured = capture(version)
        if evidence is not None:
            evidence.review_numbers.append((version.review.round_no, captured[0].number if captured[0] else 0))
        triggers, rows = asset_plan_triggers._read(asset, version, True, captured)
        exemption = asset_maintenance_exemption._assess(
            asset, version, True, load_chain(asset, version), captured[0]
        )
        inspection_sources = inspection_history.capture(version)
        if evidence is not None:
            review = inspection_sources[0]
            evidence.review_numbers.append((version.review.round_no, review.number if review else 0))
        if captured[0] != inspection_sources[0]:
            raise ValidationError("复核版本不一致。", code="review_inconsistent")
        inspections = asset_plan_inspections._current(asset, version, inspection_sources)
        order = tuple(row.pk for row in rows)
        report = summarize_plan(triggers, exemption, order, inspections=inspections)
        changes = {r.item.plan_item_id: r.last for r in (*triggers.items, *inspections.items) if r.last}
        last = tuple(changes[pk] for pk in order if pk in changes)
        return DraftFacts(report, version.plan_id, version.pk, last, exemption, triggers.draft)
    except ValidationError as exc:
        if getattr(exc, "code", None) not in ("plan_inconsistent", "review_inconsistent"):
            raise
        # A failed applicability review says nothing about the independently pinned selection.
        selection = None
        if exc.code == "review_inconsistent":
            try:
                selection = _restore(asset, version)
            except ValidationError as error:
                if error.code != "plan_inconsistent":
                    raise
        return DraftFacts(_unverified(asset, version.number, exc.code), version.plan_id, version.pk,
                          selection=selection)


def _read_once(asset_id: UUID) -> ReadinessReport:
    return _read_facts(asset_id).report


def read_plan_readiness(asset_id: UUID) -> ReadinessReport:
    return consistent_read(asset_id, _read_once)
