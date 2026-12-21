"""Freeze manually transcribed legacy rows without interpreting source text."""

from collections import defaultdict
from dataclasses import dataclass, fields, replace
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError

from apps.assets.models import normalize_asset_code

from .checklist_catalog import ChecklistCadence, ChecklistResponsible, task_key


@dataclass(frozen=True, kw_only=True)
class LegacyPlanRow:
    source_ref: str | None = None
    sheet: str | None = None
    row_number: int | None = None
    asset_code: str | None = None
    asset_id: UUID | None = None
    former_code: bool = False
    task_id: str | None = None
    description_cn: str | None = None
    responsible: str | None = None
    cadence: str | None = None
    period_text: str | None = None
    parameters: dict | tuple | None = None
    reference: str | None = None


@dataclass(frozen=True)
class Issue:
    code: str
    path: str
    advice: str
    related: tuple[int, ...] = ()


@dataclass(frozen=True)
class PreparedRow:
    position: int
    raw: LegacyPlanRow
    location: tuple[str, str, int] | None
    asset_key: str | None
    task_key: str | None
    description: str | None
    responsible: ChecklistResponsible | None
    cadence: ChecklistCadence | None
    values: tuple[tuple[str, object], ...]
    issues: tuple[Issue, ...]


def _scalar(value):
    if type(value) is datetime:
        return type(value.tzinfo) in (timezone, ZoneInfo, type(None))
    return type(value) in (str, int, bool, float, UUID, Decimal, type(None), ChecklistResponsible, ChecklistCadence)


def _snapshot(row, issues):
    data = {}
    for field in fields(row):
        if field.name == "parameters":
            continue
        value = getattr(row, field.name)
        if not _scalar(value):
            issues.append(Issue("invalid_field", field.name, "请核实原字段类型"))
            value = None
        data[field.name] = value
    pairs = []
    if type(row.parameters) is dict:
        for key, value in row.parameters.items():
            if type(key) is not str or not key.strip() or "\x00" in key:
                issues.append(Issue("invalid_field", "parameters", "请核实参数名"))
            elif not _scalar(value):
                issues.append(Issue("invalid_field", f"parameters.{key}", "请核实参数类型"))
            else:
                pairs.append((key, value))
    elif row.parameters is not None:
        issues.append(Issue("invalid_field", "parameters", "请使用参数字典"))
    return LegacyPlanRow(**data, parameters=tuple(pairs))


def _prepare(position, row):
    issues = []
    raw = _snapshot(row, issues)
    rejected = {i.path for i in issues}

    def text(name, *, optional=False, choices=None):
        if name in rejected:
            return None
        value = getattr(raw, name)
        if value is None or (isinstance(value, str) and not value.strip()):
            if not optional:
                issues.append(Issue("missing_field", name, "请补充原字段"))
            return None
        if isinstance(value, str) and "\x00" not in value and not any(0xD800 <= ord(c) <= 0xDFFF for c in value):
            if not choices:
                return value.strip()
            try:
                return choices(value.strip().casefold())
            except ValueError:
                pass
        issues.append(Issue("invalid_field", name, "请核实字段类型和取值"))
        return None

    source, sheet = text("source_ref"), text("sheet")
    location = None
    if type(raw.row_number) is int and raw.row_number > 0:
        if source and sheet:
            location = source, sheet, raw.row_number
    elif "row_number" not in rejected:
        issues.append(Issue("invalid_field", "row_number", "请提供正整数行号"))
    asset = text("asset_code")
    if raw.asset_id is not None and type(raw.asset_id) is not UUID:
        issues.append(Issue("invalid_field", "asset_id", "请核实设备 UUID"))
    if type(raw.former_code) is not bool and "former_code" not in rejected:
        issues.append(Issue("invalid_field", "former_code", "请明确是否为旧号"))
    task = text("task_id")
    description = text("description_cn")
    responsible = text("responsible", choices=ChecklistResponsible)
    cadence = text("cadence", choices=ChecklistCadence)
    text("period_text", optional=True)
    text("reference", optional=True)
    return PreparedRow(
        position, raw, location, normalize_asset_code(asset) if asset else None,
        task_key(task) if task else None, description, responsible, cadence, raw.parameters, tuple(issues),
    )


def prepare_rows(catalog_id: UUID, rows: tuple[LegacyPlanRow, ...]) -> tuple[PreparedRow, ...]:
    if type(catalog_id) is not UUID or type(rows) is not tuple or not rows:
        raise ValidationError("请指定目录 UUID 和非空旧行元组", code="invalid_preflight")
    locations = defaultdict(list)
    result = []
    for position, row in enumerate(rows, 1):
        if type(row) is not LegacyPlanRow:
            raise ValidationError("第 %(position)s 项不是旧计划行", code="invalid_preflight",
                                  params={"position": position})
        prepared = _prepare(position, row)
        result.append(prepared)
        if prepared.location:
            locations[prepared.location].append(position)
    for positions in locations.values():
        if len(positions) > 1:
            issue = Issue("source_duplicate", "location", "核实重复来源", tuple(positions))
            for pos in positions:
                item = result[pos - 1]
                result[pos - 1] = replace(item, issues=(*item.issues, issue))
    return tuple(result)
