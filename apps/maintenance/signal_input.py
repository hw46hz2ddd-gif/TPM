"""Freeze one ordered candidate signal list and retain field-level evidence."""

from __future__ import annotations

from dataclasses import dataclass

from apps.assets.models import normalize_asset_code

from .checklist_catalog import task_key


@dataclass
class SignalRow:
    asset_code: str
    signal: str
    source: str
    condition: str
    reset: str
    task_id: str | None = None
    reference: str | None = None
    sheet: str | None = None
    number: int | None = None
    note: str | None = None


@dataclass
class SignalList:
    ref: str
    version: str
    source: str
    rows: list[SignalRow] | tuple[SignalRow, ...]


@dataclass(frozen=True)
class Unavailable:
    type_name: str


@dataclass(frozen=True)
class Issue:
    position: int | None
    field: str
    code: str
    reason: str
    advice: str


@dataclass(frozen=True)
class Header:
    ref: str | None
    version: str | None
    source: str | None
    raw: tuple[tuple[str, object], ...]
    valid: bool
    issues: tuple[Issue, ...]


@dataclass(frozen=True)
class Row:
    asset_code: str | None
    signal: str | None
    source: str | None
    condition: str | None
    reset: str | None
    task_id: str | None
    reference: str | None
    sheet: str | None
    number: int | None
    note: str | None
    raw: tuple[tuple[str, object], ...]
    position: int
    located: bool
    asset_key: str | None
    owner_key: str | None
    owner_state: str
    valid: bool
    issues: tuple[Issue, ...]


@dataclass(frozen=True)
class Prepared:
    header: Header
    rows: tuple[Row, ...]


_HEADER_FIELDS = ("ref", "version", "source")
_LOCATION_FIELDS = ("asset_code", "signal", "source")
_REQUIRED_FIELDS = (*_LOCATION_FIELDS, "condition", "reset")
_ROW_FIELDS = (*_REQUIRED_FIELDS, "task_id", "reference", "sheet", "number", "note")


def clean(value: object) -> str | None:
    if type(value) is str and "\x00" not in value:
        return value.strip() or None
    return None


def _freeze(value: object) -> object:
    value_type = type(value)
    if value is None or any(value_type is scalar for scalar in (str, int, bool, float, bytes)):
        return value
    # Read the built-in type name directly, bypassing custom metaclass access.
    name = type.__dict__["__name__"].__get__(value_type)
    return Unavailable(str.__str__(name))


def _text_issue(position: int | None, field: str, value: object) -> Issue:
    if value is None:
        reason = "缺少必填文本"
    elif type(value) is not str:
        reason = "字段不是文本"
    elif "\x00" in value:
        reason = "字段文本含空字符"
    else:
        reason = "字段文本为空白"
    return Issue(position, field, "invalid_text", reason, "请核对原始输入并填写有效文本")


def prepare_signals(candidate: SignalList) -> Prepared:
    """Copy declared fields while the caller keeps the candidate stable."""
    if type(candidate) is not SignalList:
        raise TypeError("请提供一版候选信号清单")
    records = getattr(candidate, "rows", None)
    if type(records) is not list and type(records) is not tuple:
        raise TypeError("请提供有序的候选信号记录")

    raw = tuple((field, _freeze(getattr(candidate, field, None))) for field in _HEADER_FIELDS)
    values = {field: clean(value) for field, value in raw}
    issues = tuple(_text_issue(None, field, value) for field, value in raw if values[field] is None)
    header = Header(**values, raw=raw, valid=not issues, issues=issues)
    rows = tuple(_prepare_row(position, item) for position, item in enumerate(records, 1))
    return Prepared(header, rows)


def _prepare_row(position: int, item: object) -> Row:
    if type(item) is not SignalRow:
        issue = Issue(position, "row", "invalid_row", "信号记录格式无效", "请核对原始输入并提供一条信号记录")
        return Row(
            **dict.fromkeys(_ROW_FIELDS), raw=(("row", _freeze(item)),), position=position,
            located=False, asset_key=None, owner_key=None, owner_state="invalid",
            valid=False, issues=(issue,),
        )

    raw = tuple((field, _freeze(getattr(item, field, None))) for field in _ROW_FIELDS)
    values = {}
    issues = []
    for field, value in raw:
        if field == "number":
            if value is not None and (type(value) is not int or value < 1):
                issues.append(Issue(position, field, "invalid_number", "原行号无效", "请填写正整数原行号"))
                value = None
            values[field] = value
            continue
        values[field] = clean(value)
        if values[field] is None and (value is not None or field in _REQUIRED_FIELDS):
            issues.append(_text_issue(position, field, value))

    asset_code = values["asset_code"]
    asset_key = normalize_asset_code(asset_code) if asset_code is not None else None
    owner = values["task_id"]
    owner_key = None
    if owner is not None:
        owner_key = task_key(owner)
        owner_state = "explicit"
    elif dict(raw)["task_id"] is None:
        owner_state = "omitted"
    else:
        owner_state = "invalid"

    return Row(
        **values, raw=raw, position=position,
        located=all(values[field] is not None for field in _LOCATION_FIELDS),
        asset_key=asset_key, owner_key=owner_key, owner_state=owner_state,
        valid=all(values[field] is not None for field in _REQUIRED_FIELDS), issues=tuple(issues),
    )
