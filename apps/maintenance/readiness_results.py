"""Immutable results for the current plan. Completeness grants no authority to execute."""

from dataclasses import dataclass, replace
from uuid import UUID

from django.core.exceptions import ValidationError

from .applicability_results import Counts, ReviewedItem, Status
from .asset_plan_history import AssetRef, PlanDraft
from .exemption_results import ExemptionResult
from .inspection_results import InspectionResult
from .trigger_results import TriggerResult, TriggerRow


@dataclass(frozen=True)
class TemplateRef:
    template_id: UUID
    number: int
    current_number: int


@dataclass(frozen=True)
class ReadinessRow:
    position: int
    item: ReviewedItem
    state: str | None = None
    last_number: int | None = None
    values: tuple[tuple[str, object], ...] = ()
    missing: tuple[str, ...] = ()
    external: tuple[str, ...] = ()


def _configuration_row(position: int, trigger: TriggerRow) -> ReadinessRow:
    if trigger.item.status != Status.APPLICABLE:
        return ReadinessRow(position, trigger.item)
    return ReadinessRow(
        position, trigger.item, trigger.state, trigger.last.number if trigger.last else None,
        trigger.values, trigger.missing, trigger.external,
    )


@dataclass(frozen=True)
class ExemptionView:
    eligible: bool | None
    state: str
    action: str | None = None
    reason: str = ""
    reference: str = ""
    history_number: int | None = None


def exemption_view(result: ExemptionResult) -> ExemptionView:
    if result.state == "damaged":
        return ExemptionView(None, result.state)
    previous = result.latest.number if result.latest else None
    if not result.can_record:
        state = "obsolete" if result.state == "reconfirm_required" else result.state
        return ExemptionView(False, state, history_number=previous)
    if result.state == "recorded" and result.current is not None:
        return ExemptionView(True, result.state, reason=result.current.reason, reference=result.current.reference)
    action = "reconfirm" if result.state == "reconfirm_required" else "record"
    return ExemptionView(True, result.state, action=action, history_number=previous)


@dataclass(frozen=True)
class Problem:
    area: str
    code: str
    number: int | None = None
    position: int | None = None


@dataclass(frozen=True)
class ReadinessReport:
    asset: AssetRef
    state: str
    maintenance: str = "not_applicable"
    operator: str = "not_applicable"
    maintenance_basis: str = ""
    operator_note: str = ""
    exemption: ExemptionView | None = None
    scope: str = "仅核对本阶段资料"
    draft_number: int | None = None
    review_number: int | None = None
    config_number: int | None = None
    exemption_number: int | None = None
    catalog_id: UUID | None = None
    round_no: int | None = None
    templates: tuple[TemplateRef, ...] = ()
    rows: tuple[ReadinessRow, ...] = ()
    maintenance_counts: Counts | None = None
    operator_counts: Counts | None = None
    problems: tuple[Problem, ...] = ()
    pending_ids: tuple[int, ...] = ()
    configuration_ids: tuple[int, ...] = ()
    reconfirm_ids: tuple[int, ...] = ()
    incomplete_ids: tuple[int, ...] = ()
    external: tuple[tuple[int, str], ...] = ()
    inspection_number: int | None = None
    inspection_state: str = "not_applicable"
    inspection_configuration_ids: tuple[int, ...] = ()
    inspection_reconfirm_ids: tuple[int, ...] = ()


def _counts(items: tuple[ReviewedItem, ...]) -> Counts:
    states = [i.status for i in items]
    return Counts(states.count(Status.PENDING), states.count(Status.APPLICABLE), states.count(Status.EXCLUDED))


def _problems(
    triggers: TriggerResult, inspections: InspectionResult, exemption: ExemptionResult, rows: tuple[ReadinessRow, ...],
) -> tuple[Problem, ...]:
    issues = []
    for area, result in (("configuration", triggers), ("inspection", inspections)):
        if "history_inconsistent" in result.blockers:
            issues.append(Problem(area, "history_inconsistent"))
            continue
        ids = {r.item.plan_item_id for r in result.items if r.state == "unverified"}
        issues.extend(Problem(area, "unverified", position=r.position) for r in rows if r.item.plan_item_id in ids)
    if exemption.state == "damaged":
        issues.append(Problem("exemption", "damaged"))
    return tuple(issues)


def _ordered_rows(
    triggers: TriggerResult, inspections: InspectionResult, exemption: ExemptionResult, order: tuple[int, ...],
) -> tuple[ReadinessRow, ...]:
    draft = triggers.draft
    maintenance = tuple(row.item for row in triggers.items)
    basis = exemption.pending + exemption.applicable + exemption.excluded
    configured = {t.item.plan_item_id: t for t in (*triggers.items, *inspections.items)}
    if (draft is None or draft != exemption.draft or draft != inspections.draft
            or triggers.asset != exemption.asset or triggers.asset != inspections.asset
            or triggers.review_number != exemption.review_number or triggers.review_number != inspections.review_number
            or tuple(r.item for r in inspections.items) != triggers.operator
            or len(order) != len(maintenance) + len(triggers.operator)
            or len(order) != len(configured) or set(order) != configured.keys()
            or len(basis) != len(maintenance) or {i.plan_item_id: i for i in basis} != {i.plan_item_id: i for i in maintenance}
            or exemption.operator_pending != tuple(i for i in triggers.operator if i.status == Status.PENDING)):
        raise ValidationError("本稿来源或判断不一致。", code="review_inconsistent")
    return tuple(_configuration_row(pos, configured[pk]) for pos, pk in enumerate(order, 1))


def _gaps(items: tuple[TriggerRow, ...], replaced: bool) -> tuple[tuple[int, ...], tuple[int, ...]]:
    if replaced:
        return (), ()
    gaps = tuple(r.item.plan_item_id for r in items if r.state in ("empty", "partial", "reconfirm_required"))
    reconfirm = tuple(r.item.plan_item_id for r in items if r.state == "reconfirm_required")
    return gaps, reconfirm


def template_refs(draft: PlanDraft) -> tuple[TemplateRef, ...]:
    current = {r.template_id: r.current_number for r in draft.replacements}
    return tuple(TemplateRef(t.template_id, t.number, current.get(t.template_id, t.number))
                 for t in draft.templates)


def summarize_plan(
    triggers: TriggerResult, exemption: ExemptionResult, order: tuple[int, ...], *, inspections: InspectionResult,
) -> ReadinessReport:
    rows = _ordered_rows(triggers, inspections, exemption, order)
    draft = triggers.draft
    templates = template_refs(draft)
    problems = _problems(triggers, inspections, exemption, rows)
    replaced = bool(draft.replacements)
    pending = () if replaced else tuple(r.item.plan_item_id for r in rows if r.item.status == Status.PENDING)
    gaps, reconfirm = _gaps(triggers.items, replaced)
    inspection_gaps, inspection_reconfirm = _gaps(inspections.items, replaced)
    incomplete = set(pending) | set(gaps) | set(inspection_gaps)
    m_counts = _counts(tuple(t.item for t in triggers.items))
    o_counts = _counts(triggers.operator)
    reason = exemption_view(exemption)
    need = "plan" if m_counts.applicable else "pending" if m_counts.pending else "exemption"
    maintenance_state = "仍需补录" if m_counts.pending or gaps or reason.action else "已齐"
    operator = "待判断" if o_counts.pending else "判断已齐" if triggers.operator else "无点检项"
    if o_counts.pending or inspection_gaps:
        inspection_state = "仍需补录"
    elif o_counts.applicable:
        inspection_state = "已齐"
    else:
        inspection_state = "无适用点检项" if triggers.operator else "无点检项"
    state = "仍需补录" if incomplete or reason.action else "本阶段资料已齐"
    if replaced:
        state = maintenance_state = inspection_state = "须重选"
        reason = replace(reason, action=None)
    if problems:
        state = "无法核实"
        if any(p.area == "inspection" for p in problems):
            inspection_state = state
        if any(p.area in ("configuration", "exemption") for p in problems):
            maintenance_state = state
    return ReadinessReport(
        asset=triggers.asset, draft_number=draft.summary.number,
        state=state, maintenance=maintenance_state, maintenance_basis=need, exemption=reason, problems=problems,
        operator=operator, operator_note="仅核对点检草稿，尚未批准执行" if o_counts.applicable else "",
        review_number=triggers.review_number, inspection_state=inspection_state, inspection_number=inspections.number,
        config_number=None if "history_inconsistent" in triggers.blockers else triggers.number,
        exemption_number=None if exemption.state == "damaged" else exemption.number,
        catalog_id=draft.summary.catalog_id, round_no=draft.summary.round_no, templates=templates, rows=rows,
        pending_ids=pending, configuration_ids=gaps, reconfirm_ids=reconfirm,
        inspection_configuration_ids=inspection_gaps, inspection_reconfirm_ids=inspection_reconfirm,
        incomplete_ids=tuple(pk for pk in order if pk in incomplete),
        external=tuple(dict.fromkeys((r.item.plan_item_id, key) for r in rows for key in r.external)),
        maintenance_counts=m_counts, operator_counts=o_counts,
    )
