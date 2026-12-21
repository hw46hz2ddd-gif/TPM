"""Version 1 evidence. Decoding never consults the current plan or template."""

from dataclasses import asdict, dataclass, fields, is_dataclass
from datetime import datetime
from enum import StrEnum
from hashlib import sha256
import json
from typing import get_args, get_origin
from uuid import UUID

from django.core.exceptions import ValidationError
from django.utils.timezone import is_aware

from . import applicability_history, exemption_history, inspection_history, trigger_history
from .applicability_results import Counts, ReviewSummary, summarize
from .asset_plan_history import AssetRef, _require_version, _restore_with_items
from .asset_plan_readiness import _read_once
from .checklist_catalog import SHEET_CADENCES, task_key
from .inspection_rules import assess_inspection
from .models import InspectionBatch, TriggerBatch
from .readiness_results import ReadinessReport
from .selection_comparison import SelectionSource
from .trigger_rules import assess, decode, encode


@dataclass(frozen=True)
class Header:
    asset: AssetRef
    plan_id: int
    version_id: int
    draft_number: int
    created_by_id: int
    created_at: datetime
    reason: str
    item_count: int
    catalog_id: UUID
    approval_id: int
    round_no: int
    review_id: int
    review_number: int
    config_id: int | None
    config_number: int
    inspection_id: int | None
    inspection_number: int
    exemption_id: int | None
    exemption_number: int
    maintenance_counts: Counts
    operator_counts: Counts


@dataclass(frozen=True)
class JudgmentEvidence:
    id: int
    status: str
    note: str
    origin_id: int
    origin: ReviewSummary


@dataclass(frozen=True)
class Configuration:
    entry_id: int
    batch_id: int
    number: int
    review_number: int
    action: str
    actor_id: int
    created_at: datetime
    change_reason: str
    values: tuple[tuple[str, object], ...]


@dataclass(frozen=True)
class FrozenRow:
    position: int
    plan_item_id: int
    template_item_id: int
    task_key: str
    source: SelectionSource
    judgment: JudgmentEvidence
    config: Configuration | None
    external: tuple[str, ...]


@dataclass(frozen=True)
class Exemption:
    state: str
    number: int
    reason: str = ""
    reference: str = ""
    excluded: tuple[int, ...] = ()
    review_number: int | None = None
    action: str = ""
    actor_id: int | None = None
    created_at: datetime | None = None
    change_reason: str = ""


@dataclass(frozen=True)
class Snapshot:
    header: Header
    rows: tuple[FrozenRow, ...]
    exemption: Exemption
    external: tuple[tuple[int, str], ...]


@dataclass(frozen=True)
class Candidate:
    report: ReadinessReport
    snapshot: Snapshot | None = None
    problem: str = ""


def _require(ok):
    if not ok:
        raise ValueError("inconsistent submission evidence")


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _scalar(value):
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(type(value))


def pack(snapshot: Snapshot) -> tuple[dict, str]:
    data = asdict(snapshot)
    data["format"] = 1
    for row in data["rows"]:
        if row["config"]:
            cfg = row["config"]
            cfg["values"] = encode(dict(cfg["values"]))
    payload = json.loads(json.dumps(data, default=_scalar))
    return payload, sha256(_canonical(payload).encode()).hexdigest()


def _restore(kind, value):
    # Only follow annotations of the fixed snapshot schema. Never load a class named by the payload.
    if type(None) in get_args(kind):
        return None if value is None else _restore(get_args(kind)[0], value)
    if get_origin(kind) is tuple:
        _require(type(value) is list)
        args = get_args(kind)
        if args[-1] is Ellipsis:
            return tuple(_restore(args[0], v) for v in value)
        return tuple(_restore(t, v) for t, v in zip(args, value, strict=True))
    if is_dataclass(kind):
        _require(type(value) is dict and set(value) == {f.name for f in fields(kind)})
        return kind(**{
            f.name: tuple(sorted(decode(value[f.name]).items()))
            if kind is Configuration and f.name == "values" else _restore(f.type, value[f.name])
            for f in fields(kind)
        })
    if kind is datetime:
        stamp = datetime.fromisoformat(value)
        _require(is_aware(stamp))
        return stamp
    if kind is UUID or issubclass(kind, StrEnum):
        _require(type(value) is str)
        return kind(value)
    _require(type(value) is kind)
    if kind is str:
        _require("\x00" not in value)
    return value


def _validate_links(snap):
    """A sequence number and its primary key must identify the same record throughout."""
    h = snap.header
    ids = {("review", h.review_number): h.review_id}
    if h.config_number:
        ids["maintenance", h.config_number] = h.config_id
    if h.inspection_number:
        ids["operator", h.inspection_number] = h.inspection_id
    origins, batches, entries = {}, {}, set()
    _require(len({row.judgment.id for row in snap.rows}) == len(snap.rows))
    for row in snap.rows:
        j, cfg = row.judgment, row.config
        _require(ids.setdefault(("review", j.origin.number), j.origin_id) == j.origin_id)
        _require(j.origin.actor_id > 0 and origins.setdefault(j.origin_id, j.origin) == j.origin)
        if cfg is None:
            continue
        # Maintenance and inspection use distinct batch and entry tables.
        role = row.source.source.item.responsible
        _require((role, cfg.entry_id) not in entries)
        entries.add((role, cfg.entry_id))
        _require(ids.setdefault((role, cfg.number), cfg.batch_id) == cfg.batch_id)
        metadata = (cfg.review_number, cfg.actor_id, cfg.created_at, cfg.change_reason)
        _require(cfg.actor_id > 0 and batches.setdefault((role, cfg.batch_id), metadata) == metadata)
    _require(len({(kind, pk) for (kind, _), pk in ids.items()}) == len(ids))


def _validate(snap):
    h = snap.header
    _require(h.item_count == len(snap.rows) > 0 and h.reason.strip())
    _require(min(h.version_id, h.plan_id, h.created_by_id, h.draft_number, h.approval_id,
                 h.round_no, h.review_id, h.review_number) > 0)
    for pk, number in ((h.config_id, h.config_number), (h.inspection_id, h.inspection_number),
                       (h.exemption_id, h.exemption_number)):
        _require((number == 0 and pk is None) or (0 < number < 2**31 and pk and pk > 0))
    for attr in ("task_key", "plan_item_id", "template_item_id"):
        _require(len({getattr(r, attr) for r in snap.rows}) == h.item_count)
    _validate_links(snap)
    states = {"maintenance": [], "operator": []}
    versions = {}
    for index, row in enumerate(snap.rows, 1):
        src, j, cfg = row.source, row.judgment, row.config
        item = src.source.item
        _require(row.position == index and min(row.plan_item_id, row.template_item_id, j.id, j.origin_id) > 0)
        _require(src.selected and src.source.version.id == h.catalog_id and src.source.id > 0)
        _require(versions.setdefault(src.template_id, src.number) == src.number > 0)
        _require(item.task_id.strip() and item.description_cn.strip() and row.task_key == task_key(item.task_id))
        _require((item.sheet_name, item.cadence) in SHEET_CADENCES and item.source_row_number > 0)
        _require(src.steps and src.acceptance.strip() and src.name.strip() and src.source_ref.strip()
                 and src.source_version.strip() and all(v.strip() for s in src.steps for v in asdict(s).values()))
        _require(j.note.strip() and j.origin.reason.strip() and h.created_at <= j.origin.created_at)
        _require(0 < j.origin.number <= h.review_number and j.origin.item_count == h.item_count)
        states[item.responsible].append(j.status)
        if j.status == "excluded":
            _require(cfg is None and not row.external)
            continue
        maintenance = item.responsible == "maintenance"
        head = h.config_number if maintenance else h.inspection_number
        _require(j.status == "applicable" and cfg and 0 < cfg.number <= head)
        _require(cfg.entry_id > 0 and cfg.batch_id > 0)
        _require(cfg.change_reason.strip() and cfg.action in ("save", "reconfirm")
                 and j.origin.number <= cfg.review_number <= h.review_number and cfg.created_at >= j.origin.created_at)
        result = (assess if maintenance else assess_inspection)(item.cadence, dict(cfg.values))
        _require(not result.missing and result.values == cfg.values and result.external == row.external)
    for role, counts in (("maintenance", h.maintenance_counts), ("operator", h.operator_counts)):
        _require(counts == Counts(0, states[role].count("applicable"), states[role].count("excluded")))
    _require(snap.external == tuple((r.plan_item_id, k) for r in snap.rows for k in r.external))
    e = snap.exemption
    _require(e.number == h.exemption_number)
    if h.maintenance_counts.applicable:
        _require(e.state in ("unrecorded", "obsolete", "withdrawn") and e == Exemption(e.state, e.number))
    else:
        _require(e.state == "recorded" and e.number and e.reason.strip() and e.reference.strip()
                 and e.actor_id and e.created_at and e.change_reason.strip() and e.action in ("record", "correct", "reconfirm")
                 and 0 <= e.review_number <= h.review_number)
        _require(e.excluded == tuple(r.plan_item_id for r in snap.rows if r.source.source.item.responsible == "maintenance"))


def unpack(payload: dict, digest: str) -> Snapshot:
    try:
        _require(type(payload) is dict and type(payload.get("format")) is int and payload["format"] == 1)
        _require(sha256(_canonical(payload).encode()).hexdigest() == digest)
        snap = _restore(Snapshot, {k: v for k, v in payload.items() if k != "format"})
        _validate(snap)
        _require(pack(snap)[1] == digest)
        return snap
    except (TypeError, ValueError, KeyError, AttributeError, ArithmeticError, ValidationError, RecursionError) as exc:
        raise ValidationError("送审快照无法核实。", code="simulation_snapshot_invalid") from exc


def _configs(history, model, asset, version, draft, rows, review, number):
    captured = history.capture(version)
    _require(captured[0] == review and captured[1] == number)
    result = history.verify(asset, version, captured, draft, rows)
    _require(not result.problem)
    ids = dict(model.objects.filter(pk__in=captured[2], version=version).values_list("number", "pk"))
    _require(len(ids) == number)
    # Batches are newest first. Pin each row to its own last entry.
    latest = {}
    for batch in result.batches:
        for change in batch.changes:
            latest.setdefault(change.plan_item_id, (batch, change))
    return ids, latest


def _build(report):
    asset = report.asset
    version = _require_version(asset, None)
    draft, rows = _restore_with_items(asset, version)
    _require(not draft.replacements and version.number == report.draft_number
             and version.catalog_id == report.catalog_id and version.review.round_no == report.round_no)
    review = applicability_history.review_for(version)
    _require(review and review.number == report.review_number)
    decisions = applicability_history.snapshot(version, review, rows)
    context = (asset, version, draft, rows, review)
    m_ids, maintenance = _configs(trigger_history, TriggerBatch, *context, report.config_number)
    o_ids, inspections = _configs(inspection_history, InspectionBatch, *context, report.inspection_number)
    chain = exemption_history.load_chain(asset, version)
    events = exemption_history.verify_chain(asset, version, chain, draft, rows)
    _require(not events.problem and events.number == report.exemption_number)
    exemption_id = chain[1][-1].pk if events.number else None
    view = report.exemption
    exemption = Exemption(view.state, events.number)
    if view.state == "recorded":
        record = events.entries[0].record
        _require(record and record.reason == view.reason and record.reference == view.reference)
        exemption = Exemption(view.state, events.number, record.reason, record.reference,
                              tuple(i.plan_item_id for i in record.excluded), record.review_number,
                              record.action, record.actor_id, record.created_at, record.change_reason)
    header = Header(asset, version.plan_id, version.pk, version.number, version.created_by_id, version.created_at,
                    version.reason, version.item_count, version.catalog_id, version.review_id, report.round_no,
                    review.pk, review.number, m_ids.get(report.config_number), report.config_number,
                    o_ids.get(report.inspection_number), report.inspection_number, exemption_id, events.number,
                    report.maintenance_counts, report.operator_counts)
    frozen = []
    for line, row, source in zip(report.rows, rows, draft.items, strict=True):
        item = line.item
        d = decisions[row.pk]
        _require(item.plan_item_id == row.pk and source == item.source and d.origin_id
                 and (item.status, item.note, item.origin) == (d.status, d.note, summarize(d.origin)))
        judgment = JudgmentEvidence(d.pk, d.status, d.note, d.origin_id, item.origin)
        cfg = None
        if item.status == "applicable":
            ids, latest = (m_ids, maintenance) if source.source.item.responsible == "maintenance" else (o_ids, inspections)
            batch, change = latest[row.pk]
            _require(line.last_number == batch.number and not change.problem and change.origin == item.origin
                     and encode(dict(line.values)) == encode(dict(change.values)))
            cfg = Configuration(change.entry_id, ids[batch.number], batch.number, batch.review_number, change.action,
                                batch.actor_id, batch.created_at, batch.change_reason, line.values)
        frozen.append(FrozenRow(line.position, row.pk, row.template_item_id, row.task.task_key,
                                source, judgment, cfg, line.external))
    candidate = Snapshot(header, tuple(frozen), exemption, report.external)
    _validate(candidate)
    return candidate


def capture_candidate(asset_id: UUID) -> Candidate:
    report = _read_once(asset_id)
    if report.state != "本阶段资料已齐":
        return Candidate(report)
    try:
        return Candidate(report, _build(report))
    except (ValueError, KeyError, ValidationError, IndexError):
        return Candidate(report, problem="evidence_inconsistent")
