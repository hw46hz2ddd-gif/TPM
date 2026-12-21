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
class ReadinessReport:
    asset: AssetRef
    state: str
    maintenance: str = "not_applicable"
    operator: str = "not_applicable"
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
    return ReadinessReport(
        asset=triggers.asset, state="仍需补录", draft_number=draft.summary.number,
        review_number=triggers.review_number, config_number=triggers.number, exemption_number=exemption.number,
        catalog_id=draft.summary.catalog_id, round_no=draft.summary.round_no, templates=templates, rows=rows,
        pending_ids=pending, configuration_ids=gaps,
        reconfirm_ids=tuple(r.item.plan_item_id for r in rows if r.state == "reconfirm_required"),
        incomplete_ids=tuple(pk for pk in order if pk in incomplete),
        external=tuple(dict.fromkeys((r.item.plan_item_id, key) for r in rows for key in r.external)),
        maintenance_counts=_counts(maintenance), operator_counts=_counts(triggers.operator),
    )
