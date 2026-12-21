"""Immutable results for the current plan. Completeness grants no authority to execute."""

from dataclasses import dataclass
from uuid import UUID

from django.core.exceptions import ValidationError

from .applicability_results import Counts, ReviewedItem, Status
from .asset_plan_history import AssetRef
from .exemption_results import ExemptionResult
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


def maintenance_row(position: int, trigger: TriggerRow) -> ReadinessRow:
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
    previous = result.latest.number if result.latest else None
    if not result.can_record:
        state = "obsolete" if result.state == "reconfirm_required" else result.state
        return ExemptionView(False, state, history_number=previous)
    if result.state == "recorded" and result.current is not None:
        return ExemptionView(True, result.state, reason=result.current.reason, reference=result.current.reference)
    action = "reconfirm" if result.state == "reconfirm_required" else "record"
    return ExemptionView(True, result.state, action=action, history_number=previous)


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
    pending_ids: tuple[int, ...] = ()
    configuration_ids: tuple[int, ...] = ()
    reconfirm_ids: tuple[int, ...] = ()
    incomplete_ids: tuple[int, ...] = ()
    external: tuple[tuple[int, str], ...] = ()


def _counts(items: tuple[ReviewedItem, ...]) -> Counts:
    states = [i.status for i in items]
    return Counts(states.count(Status.PENDING), states.count(Status.APPLICABLE), states.count(Status.EXCLUDED))


def summarize_plan(
    triggers: TriggerResult, exemption: ExemptionResult, order: tuple[int, ...]
) -> ReadinessReport:
    draft = triggers.draft
    maintenance = tuple(row.item for row in triggers.items)
    items = maintenance + triggers.operator
    by_id = {i.plan_item_id: i for i in items}
    basis = exemption.pending + exemption.applicable + exemption.excluded
    if (draft is None or draft != exemption.draft or triggers.asset != exemption.asset
            or triggers.review_number != exemption.review_number
            or len(order) != len(items) or set(order) != by_id.keys()
            or len(basis) != len(maintenance) or any(by_id.get(i.plan_item_id) != i for i in basis)
            or exemption.operator_pending != tuple(i for i in triggers.operator if i.status == Status.PENDING)):
        raise ValidationError("本稿来源或判断不一致。", code="review_inconsistent")

    current = {r.template_id: r.current_number for r in draft.replacements}
    templates = tuple(TemplateRef(t.template_id, t.number, current.get(t.template_id, t.number))
                      for t in draft.templates)
    configured = {t.item.plan_item_id: t for t in triggers.items}
    rows = tuple(
        maintenance_row(pos, configured[pk]) if pk in configured else ReadinessRow(pos, by_id[pk])
        for pos, pk in enumerate(order, 1)
    )
    pending = tuple(pk for pk in order if by_id[pk].status == Status.PENDING)
    gaps = tuple(r.item.plan_item_id for r in rows if r.state in ("empty", "partial", "reconfirm_required"))
    incomplete = set(pending) | set(gaps)
    m_counts = _counts(maintenance)
    o_counts = _counts(triggers.operator)
    reason = exemption_view(exemption)
    need = "plan" if m_counts.applicable else "pending" if m_counts.pending else "exemption"
    maintenance_open = m_counts.pending or gaps or reason.action
    operator = "待判断" if o_counts.pending else "判断已齐" if triggers.operator else "无点检项"
    return ReadinessReport(
        asset=triggers.asset, draft_number=draft.summary.number,
        state="仍需补录" if maintenance_open or o_counts.pending else "本阶段资料已齐",
        maintenance="仍需补录" if maintenance_open else "已齐", maintenance_basis=need, exemption=reason,
        operator=operator, operator_note="点检执行配置尚未交付" if o_counts.applicable else "",
        review_number=triggers.review_number, config_number=triggers.number, exemption_number=exemption.number,
        catalog_id=draft.summary.catalog_id, round_no=draft.summary.round_no, templates=templates, rows=rows,
        pending_ids=pending, configuration_ids=gaps,
        reconfirm_ids=tuple(r.item.plan_item_id for r in rows if r.state == "reconfirm_required"),
        incomplete_ids=tuple(pk for pk in order if pk in incomplete),
        external=tuple(dict.fromkeys((r.item.plan_item_id, key) for r in rows for key in r.external)),
        maintenance_counts=m_counts, operator_counts=o_counts,
    )
