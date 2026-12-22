"""Freeze one ordered candidate list and retain field-level provenance."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, fields


@dataclass(frozen=True)
class DocumentRow:
    document: str
    revision: str
    page: str
    kind: str
    models: list[str] | tuple[str, ...]
    evidence: str
    manufacturer: str | None = None
    summary: str | None = None
    source_ref: str | None = None
    sheet: str | None = None
    number: int | None = None


@dataclass(frozen=True)
class DocumentList:
    ref: str
    version: str
    source: str
    rows: list[DocumentRow] | tuple[DocumentRow, ...]


@dataclass(frozen=True)
class HeaderValues:
    ref: object
    version: object
    source: object


@dataclass(frozen=True)
class Header(HeaderValues):
    raw: HeaderValues
    valid: bool


@dataclass(frozen=True)
class Issue:
    position: int | None
    member: int | None
    field: str
    code: str
    reason: str
    advice: str


@dataclass(frozen=True)
class Prepared:
    header: Header
    rows: tuple[Row, ...]
    issues: tuple[Issue, ...]


@dataclass(frozen=True)
class Unavailable:
    type_name: str


def _ordered(value):
    return type(value) is list or type(value) is tuple


# Only malformed sequences need limits. asdict expands shared subtrees on each visit.
_MAX_RAW_DEPTH = 32
_MAX_RAW_NODES = 4096


class _UnsafeShape(Exception):
    pass


def _unavailable(value):
    name = type.__dict__["__name__"].__get__(type(value))
    return Unavailable(str.__str__(name))


def _freeze(value, *, members=False):
    """Keep valid fields and every model slot outside the malformed sequence budget."""
    active = set()
    completed = {}
    remaining = _MAX_RAW_NODES

    def visit(current, depth):
        nonlocal remaining
        if current is None or any(type(current) is scalar for scalar in (str, int, bool, float, bytes)):
            return current
        if not _ordered(current) or id(current) in active:
            return _unavailable(current)
        key = id(current), depth
        if key in completed:
            frozen, size = completed[key]
            if size > remaining:
                raise _UnsafeShape
            remaining -= size
            return frozen
        if depth >= _MAX_RAW_DEPTH or len(current) + 1 > remaining:
            raise _UnsafeShape
        before = remaining
        remaining -= len(current) + 1
        active.add(id(current))
        try:
            frozen = tuple(visit(child, depth + 1) for child in current)
        finally:
            active.remove(id(current))
        completed[key] = frozen, before - remaining
        return frozen

    def snapshot(item):
        try:
            return visit(item, 0)
        except _UnsafeShape:
            return _unavailable(item)

    if members and _ordered(value):
        active.add(id(value))
        return tuple(snapshot(member) for member in value)
    return snapshot(value)


def clean(value: object) -> str | None:
    if type(value) is str and "\x00" not in value:
        return value.strip() or None
    return None


def prepare_documents(candidate: DocumentList) -> Prepared:
    if type(candidate) is not DocumentList or not _ordered(candidate.rows):
        raise TypeError("请提供一版候选资料及有序逐页清单")
    raw = HeaderValues(*(_freeze(getattr(candidate, f.name)) for f in fields(HeaderValues)))
    values = {}
    issues = []
    for field in fields(raw):
        values[field.name] = clean(getattr(raw, field.name))
        if values[field.name] is None:
            issues.append(Issue(None, None, field.name, "invalid_text", "表头文本无效", "请补充该项非空文本"))
    header = Header(**values, raw=raw, valid=not issues)
    rows = tuple(_row(pos, item) for pos, item in enumerate(tuple(candidate.rows), 1))
    issues.extend(issue for row in rows for issue in row.issues)
    return Prepared(header, rows, tuple(issues))


@dataclass(frozen=True)
class Row:
    position: int
    raw: object
    document: str | None
    revision: str | None
    page: str | None
    kind: str | None
    models: tuple[str | None, ...]
    evidence: str | None
    manufacturer: str | None
    summary: str | None
    source_ref: str | None
    sheet: str | None
    number: int | None
    located: bool
    members_valid: bool
    valid: bool
    issues: tuple[Issue, ...]


def _row(position, item):
    issues = []

    def record(field, code, reason, advice, member=None):
        issues.append(Issue(position, member, field, code, reason, advice))

    if type(item) is not DocumentRow:
        record("row", "invalid_row", "逐页记录格式无效", "请提供一条逐页声明")
        return Row(position, _freeze(item), None, None, None, None, (), None, None, None, None, None,
                   None, False, False, False, tuple(issues))

    raw = DocumentRow(*(_freeze(getattr(item, f.name), members=f.name == "models") for f in fields(DocumentRow)))
    values = {}
    for field in ("document", "revision", "page", "evidence", "manufacturer", "summary", "source_ref", "sheet"):
        supplied = getattr(raw, field)
        values[field] = clean(supplied)
        if values[field] is None and (supplied is not None or field in ("document", "revision", "page", "evidence")):
            record(field, "invalid_text", "字段文本缺失或无效", "请核对并填写该字段的非空文本")
    kind = clean(raw.kind)
    if kind not in ("complete", "partial", "exclude"):
        record("kind", "invalid_kind", "适用依据类型无效", "请标明完整、部分或排除声明")
        kind = None
    models = ()
    if type(raw.models) is tuple and raw.models:
        models = tuple(clean(value) for value in raw.models)
        counts = Counter(models)
        for index, model in enumerate(models, 1):
            if model is None:
                record("models", "invalid_member", "机型成员无效", "请核对该位置的机型文本", index)
            elif counts[model] > 1:
                record("models", "duplicate_member", "同一机型在列表中重复", "请核对重复成员位置", index)
    else:
        record("models", "invalid_models", "缺少非空有序机型列表", "请逐项列出机型")
    number = raw.number
    if number is not None and (type(number) is not int or number < 1):
        record("number", "invalid_number", "原行号无效", "请填写正整数原行号")
        number = None
    located = all(values[field] for field in ("document", "revision", "page"))
    members_valid = bool(models) and None not in models
    valid = located and members_valid and kind is not None and values["evidence"] is not None
    return Row(position, raw, **values, kind=kind, models=models, number=number, located=located,
               members_valid=members_valid, valid=valid, issues=tuple(issues))
