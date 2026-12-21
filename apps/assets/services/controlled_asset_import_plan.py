import hashlib
import hmac
import json
import re
import uuid
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connections
from django.db.migrations.recorder import MigrationRecorder
from django.db.models import Q

from apps.assets.models import (
    Asset,
    AssetApprovalImportRun,
    AssetApprovalSnapshot,
    normalize_asset_code,
)
from apps.assets.services.asset_approval_evidence import (
    APPROVAL_SCHEMA_VERSION,
    approved_literal_text,
    normalize_commissioning_value,
    serialize_approved_values,
    validate_approved_values,
)
from apps.assets.services.reviewed_asset_preflight import ReviewedAssetPreflight


PLANNER_SCHEMA_VERSION = 1
CONTROLLED_ASSET_IMPORT_NAMESPACE = uuid.UUID(
    "4e572119-7a15-5fcb-8911-52ed20c7a88f"
)
_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")


def controlled_asset_uuid(reviewed_sha256: str, asset_code_key: str) -> uuid.UUID:
    """Derive the import schema v1 UUIDv5 from the reviewed hash and normalized approved ID."""
    return uuid.uuid5(
        CONTROLLED_ASSET_IMPORT_NAMESPACE,
        f"v1:{reviewed_sha256}:{asset_code_key}",
    )


def _immutable_json_error(*_args, **_kwargs):
    raise TypeError("controlled import plan evidence is immutable")


class FrozenJSONMapping(dict[str, object]):
    """Recursively immutable JSON object used inside frozen plan rows."""

    def __init__(self, values: dict[str, object]):
        dict.__init__(
            self,
            ((key, _freeze_json_value(value)) for key, value in values.items()),
        )

    def __deepcopy__(self, memo):
        del memo
        return _mutable_json_value(self)

    __setitem__ = _immutable_json_error
    __delitem__ = _immutable_json_error
    clear = _immutable_json_error
    pop = _immutable_json_error
    popitem = _immutable_json_error
    setdefault = _immutable_json_error
    update = _immutable_json_error
    __ior__ = _immutable_json_error


class FrozenJSONList(list[object]):
    """JSON list that remains serializable while rejecting mutation."""

    def __init__(self, values: list[object]):
        list.__init__(self, (_freeze_json_value(value) for value in values))

    def __deepcopy__(self, memo):
        del memo
        return _mutable_json_value(self)

    __setitem__ = _immutable_json_error
    __delitem__ = _immutable_json_error
    append = _immutable_json_error
    clear = _immutable_json_error
    extend = _immutable_json_error
    insert = _immutable_json_error
    pop = _immutable_json_error
    remove = _immutable_json_error
    reverse = _immutable_json_error
    sort = _immutable_json_error
    __iadd__ = _immutable_json_error
    __imul__ = _immutable_json_error


def _freeze_json_value(value: object) -> object:
    if isinstance(value, dict):
        return FrozenJSONMapping(value)
    if isinstance(value, list):
        return FrozenJSONList(value)
    return value


def _mutable_json_value(value: object) -> object:
    if isinstance(value, Mapping):
        return {key: _mutable_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_mutable_json_value(item) for item in value]
    return value


@dataclass(frozen=True)
class ControlledAssetImportManifest:
    schema_version: int
    pristine_sha256: str
    reviewed_sha256: str
    approval_count: int
    duplicate_group_count: int
    criticality_counts: tuple[tuple[str, int], ...]
    blank_parent_count: int
    blank_serial_count: int
    environment_id: str
    database_name: str


@dataclass(frozen=True)
class ControlledAssetPlanRow:
    asset_id: uuid.UUID
    asset_code: str
    asset_code_key: str
    name: str
    model: str
    location: str
    commissioning_year: int
    owner_name: str
    production_line: str
    process: str
    manufacturer: str
    parent_id: uuid.UUID | None
    serial_number: str
    criticality: str
    commissioning_value: str
    description: str
    model_mark: str
    snapshot_schema_version: int
    pristine_sha256: str
    reviewed_sha256: str
    review_row_number: int
    source_row_numbers: tuple[int, ...]
    was_duplicate: bool
    approved_values: Mapping[str, object]
    review_note: str


@dataclass(frozen=True)
class ControlledAssetImportConflict:
    code: str
    message: str


@dataclass(frozen=True)
class ControlledAssetImportPlan:
    schema_version: int
    manifest: ControlledAssetImportManifest
    rows: tuple[ControlledAssetPlanRow, ...]
    asset_count_before: int
    snapshot_count_before: int
    conflicts: tuple[ControlledAssetImportConflict, ...]
    ordered_asset_id_digest: str
    canonical_plan_digest: str
    executable: bool
    artifact_authentication_tag: str


def build_controlled_asset_import_payload(
    preflight: ReviewedAssetPreflight,
    manifest: ControlledAssetImportManifest,
) -> tuple[ControlledAssetPlanRow, ...]:
    del manifest  # Target controls are digest input; Task 3 compares them to preflight.
    approvals_by_key = {}
    for approval in preflight.approvals:
        asset_code = approval.asset_code.strip()
        asset_key = normalize_asset_code(asset_code)
        if not asset_key:
            raise _invalid("批准 Asset ID 不能为空。")
        approved_values = serialize_approved_values(approval.raw_approval_values)
        validate_approved_values(approved_values)
        approved_key = normalize_asset_code(
            approved_literal_text(approved_values["values"][0])
        )
        if approved_key != asset_key:
            raise _invalid("批准证据 Asset ID 与批准 Asset ID 不一致。")
        if asset_key in approvals_by_key:
            raise _invalid("批准计划包含重复的规范化 Asset ID。")
        approvals_by_key[asset_key] = (approval, approved_values)

    parent_keys = {}
    for asset_key, (approval, _approved_values) in approvals_by_key.items():
        parent_key = normalize_asset_code(approval.parent_asset_code)
        if parent_key and parent_key not in approvals_by_key:
            raise _invalid("父资产必须属于同一批准计划。")
        if parent_key == asset_key:
            raise _invalid("资产不能以自身作为父资产。")
        parent_keys[asset_key] = parent_key or None

    ordered_keys = []
    state = {}

    def visit(asset_key: str) -> None:
        current = state.get(asset_key, 0)
        if current == 1:
            raise _invalid("批准计划的父资产关系形成循环。")
        if current == 2:
            return
        state[asset_key] = 1
        parent_key = parent_keys[asset_key]
        if parent_key is not None:
            visit(parent_key)
        state[asset_key] = 2
        ordered_keys.append(asset_key)

    for asset_key in sorted(approvals_by_key):
        visit(asset_key)

    ids_by_key = {
        asset_key: controlled_asset_uuid(preflight.reviewed_sha256, asset_key)
        for asset_key in sorted(approvals_by_key)
    }
    if len(set(ids_by_key.values())) != len(ids_by_key):
        raise _invalid("确定性资产 UUID 发生冲突。")

    rows = []
    for asset_key in ordered_keys:
        approval, approved_values = approvals_by_key[asset_key]
        if (
            not isinstance(approval.commissioning_year, int)
            or isinstance(approval.commissioning_year, bool)
            or approval.commissioning_year <= 0
        ):
            raise _invalid("投用年份必须是正整数。")
        if approval.criticality not in {"A", "B", "C"}:
            raise _invalid("关键度必须是 A、B 或 C。")
        if (
            not isinstance(approval.row_number, int)
            or isinstance(approval.row_number, bool)
            or approval.row_number <= 0
        ):
            raise _invalid("审核行号必须是正整数。")
        source_rows = approval.source_row_numbers
        if (
            not source_rows
            or any(
                not isinstance(row, int) or isinstance(row, bool) or row <= 0
                for row in source_rows
            )
            or any(left >= right for left, right in zip(source_rows, source_rows[1:]))
        ):
            raise _invalid("源行号必须是严格递增的正整数。")
        parent_key = parent_keys[asset_key]
        rows.append(
            ControlledAssetPlanRow(
                asset_id=ids_by_key[asset_key],
                asset_code=approval.asset_code.strip(),
                asset_code_key=asset_key,
                name=approval.name,
                model=approval.model,
                location=approval.location,
                commissioning_year=approval.commissioning_year,
                owner_name=approval.owner_name,
                production_line=approval.production_line,
                process=approval.process,
                manufacturer=approval.manufacturer,
                parent_id=ids_by_key[parent_key] if parent_key is not None else None,
                serial_number=approval.serial_number,
                criticality=approval.criticality,
                commissioning_value=normalize_commissioning_value(
                    approval.commissioning_value
                ),
                description=approval.description,
                model_mark=approval.model_mark,
                snapshot_schema_version=APPROVAL_SCHEMA_VERSION,
                pristine_sha256=preflight.pristine_sha256,
                reviewed_sha256=preflight.reviewed_sha256,
                review_row_number=approval.row_number,
                source_row_numbers=tuple(source_rows),
                was_duplicate=approval.is_duplicate,
                approved_values=_freeze_json_value(approved_values),
                review_note=approval.review_note,
            )
        )
    result = tuple(rows)
    _validate_mapped_rows(result)
    return result


def _validate_mapped_rows(rows: tuple[ControlledAssetPlanRow, ...]) -> None:
    for row in rows:
        asset = Asset(
            id=row.asset_id,
            asset_code=row.asset_code,
            asset_code_key=row.asset_code_key,
            name=row.name,
            model=row.model,
            location=row.location,
            commissioning_year=row.commissioning_year,
            owner_name=row.owner_name,
            production_line=row.production_line,
            process=row.process,
            manufacturer=row.manufacturer,
            parent_id=None,
            serial_number=row.serial_number,
            criticality=row.criticality,
            commissioning_value=row.commissioning_value,
            description=row.description,
            model_mark=row.model_mark,
        )
        asset.full_clean(
            exclude={"parent"},
            validate_unique=False,
            validate_constraints=False,
        )
        snapshot = AssetApprovalSnapshot(
            asset_id=None,
            import_run_id=None,
            schema_version=row.snapshot_schema_version,
            pristine_sha256=row.pristine_sha256,
            reviewed_sha256=row.reviewed_sha256,
            review_row_number=row.review_row_number,
            source_row_numbers=list(row.source_row_numbers),
            was_duplicate=row.was_duplicate,
            approved_values=deepcopy(row.approved_values),
            review_note=row.review_note,
        )
        snapshot.full_clean(
            exclude={"asset", "import_run"},
            validate_unique=False,
            validate_constraints=False,
        )


def _invalid(message: str) -> ValidationError:
    return ValidationError(message)


def _object_without_duplicate_keys(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise _invalid("JSON 对象包含重复键。")
        value[key] = item
    return value


def _reject_json_constant(_value):
    raise _invalid("JSON 不允许非有限数值。")


def _parse_json_object(content: bytes) -> dict[str, Any]:
    if not isinstance(content, bytes):
        raise _invalid("JSON 内容必须是字节。")
    try:
        text = content.decode("utf-8", errors="strict")
        value = json.loads(
            text,
            object_pairs_hook=_object_without_duplicate_keys,
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as exc:
        raise _invalid("JSON 内容无效或不规范。") from exc
    if not isinstance(value, dict):
        raise _invalid("JSON 顶层必须是对象。")
    return value


def canonical_json_bytes(value: object) -> bytes:
    try:
        rendered = json.dumps(
            value,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        )
    except (TypeError, ValueError) as exc:
        raise _invalid("值不能序列化为规范 JSON。") from exc
    return rendered.encode("utf-8")


def _require_exact_keys(value: dict[str, Any], expected: set[str], label: str) -> None:
    if set(value) != expected:
        raise _invalid(f"{label}字段不正确。")


def _require_nonnegative_int(value: object, label: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise _invalid(f"{label}必须是非负整数。")
    return value


def _require_sha256(value: object, label: str) -> str:
    if not isinstance(value, str) or _SHA256_PATTERN.fullmatch(value) is None:
        raise _invalid(f"{label}必须是 64 位小写十六进制 SHA-256。")
    return value


def _require_target(value: object, label: str) -> str:
    if not isinstance(value, str) or not value or value.strip() != value:
        raise _invalid(f"{label}必须是非空且已修整的字符串。")
    return value


def _manifest_from_object(value: object) -> ControlledAssetImportManifest:
    if not isinstance(value, dict):
        raise _invalid("执行清单必须是对象。")
    expected = {
        "schema_version",
        "pristine_sha256",
        "reviewed_sha256",
        "approval_count",
        "duplicate_group_count",
        "criticality_counts",
        "blank_parent_count",
        "blank_serial_count",
        "environment_id",
        "database_name",
    }
    _require_exact_keys(value, expected, "执行清单")
    schema_version = _require_nonnegative_int(value["schema_version"], "schema_version")
    if schema_version != PLANNER_SCHEMA_VERSION:
        raise _invalid("只支持执行清单 schema version 1。")

    criticality_value = value["criticality_counts"]
    if not isinstance(criticality_value, dict):
        raise _invalid("criticality_counts 必须是对象。")
    _require_exact_keys(criticality_value, {"A", "B", "C"}, "criticality_counts")
    criticality_counts = tuple(
        (key, _require_nonnegative_int(criticality_value[key], f"criticality_counts.{key}"))
        for key in ("A", "B", "C")
    )
    approval_count = _require_nonnegative_int(value["approval_count"], "approval_count")
    if sum(count for _key, count in criticality_counts) != approval_count:
        raise _invalid("关键度计数总和必须等于批准数量。")

    duplicate_group_count = _require_nonnegative_int(
        value["duplicate_group_count"], "duplicate_group_count"
    )
    blank_parent_count = _require_nonnegative_int(
        value["blank_parent_count"], "blank_parent_count"
    )
    blank_serial_count = _require_nonnegative_int(
        value["blank_serial_count"], "blank_serial_count"
    )
    if any(
        count > approval_count
        for count in (duplicate_group_count, blank_parent_count, blank_serial_count)
    ):
        raise _invalid("控制计数不能超过批准数量。")

    return ControlledAssetImportManifest(
        schema_version=schema_version,
        pristine_sha256=_require_sha256(value["pristine_sha256"], "pristine_sha256"),
        reviewed_sha256=_require_sha256(value["reviewed_sha256"], "reviewed_sha256"),
        approval_count=approval_count,
        duplicate_group_count=duplicate_group_count,
        criticality_counts=criticality_counts,
        blank_parent_count=blank_parent_count,
        blank_serial_count=blank_serial_count,
        environment_id=_require_target(value["environment_id"], "environment_id"),
        database_name=_require_target(value["database_name"], "database_name"),
    )


def parse_controlled_asset_import_manifest(
    content: bytes,
) -> ControlledAssetImportManifest:
    return _manifest_from_object(_parse_json_object(content))


def _manifest_to_object(manifest: ControlledAssetImportManifest) -> dict[str, object]:
    return {
        "schema_version": manifest.schema_version,
        "pristine_sha256": manifest.pristine_sha256,
        "reviewed_sha256": manifest.reviewed_sha256,
        "approval_count": manifest.approval_count,
        "duplicate_group_count": manifest.duplicate_group_count,
        "criticality_counts": dict(manifest.criticality_counts),
        "blank_parent_count": manifest.blank_parent_count,
        "blank_serial_count": manifest.blank_serial_count,
        "environment_id": manifest.environment_id,
        "database_name": manifest.database_name,
    }


def _row_to_object(row: ControlledAssetPlanRow) -> dict[str, object]:
    return {
        "asset_id": str(row.asset_id),
        "asset_code": row.asset_code,
        "asset_code_key": row.asset_code_key,
        "name": row.name,
        "model": row.model,
        "location": row.location,
        "commissioning_year": row.commissioning_year,
        "owner_name": row.owner_name,
        "production_line": row.production_line,
        "process": row.process,
        "manufacturer": row.manufacturer,
        "parent_id": str(row.parent_id) if row.parent_id is not None else None,
        "serial_number": row.serial_number,
        "criticality": row.criticality,
        "commissioning_value": row.commissioning_value,
        "description": row.description,
        "model_mark": row.model_mark,
        "snapshot_schema_version": row.snapshot_schema_version,
        "pristine_sha256": row.pristine_sha256,
        "reviewed_sha256": row.reviewed_sha256,
        "review_row_number": row.review_row_number,
        "source_row_numbers": list(row.source_row_numbers),
        "was_duplicate": row.was_duplicate,
        "approved_values": deepcopy(row.approved_values),
        "review_note": row.review_note,
    }


def _require_string(value: object, label: str) -> str:
    if not isinstance(value, str):
        raise _invalid(f"{label}必须是字符串。")
    return value


def _require_uuid(value: object, label: str) -> uuid.UUID:
    if not isinstance(value, str):
        raise _invalid(f"{label}必须是规范 UUID 字符串。")
    try:
        parsed = uuid.UUID(value)
    except ValueError as exc:
        raise _invalid(f"{label}必须是规范 UUID 字符串。") from exc
    if str(parsed) != value:
        raise _invalid(f"{label}必须是规范 UUID 字符串。")
    return parsed


def _row_from_object(
    value: object,
    manifest: ControlledAssetImportManifest,
) -> ControlledAssetPlanRow:
    if not isinstance(value, dict):
        raise _invalid("计划行必须是对象。")
    expected = {
        "asset_id",
        "asset_code",
        "asset_code_key",
        "name",
        "model",
        "location",
        "commissioning_year",
        "owner_name",
        "production_line",
        "process",
        "manufacturer",
        "parent_id",
        "serial_number",
        "criticality",
        "commissioning_value",
        "description",
        "model_mark",
        "snapshot_schema_version",
        "pristine_sha256",
        "reviewed_sha256",
        "review_row_number",
        "source_row_numbers",
        "was_duplicate",
        "approved_values",
        "review_note",
    }
    _require_exact_keys(value, expected, "计划行")
    asset_id = _require_uuid(value["asset_id"], "asset_id")
    asset_code = _require_string(value["asset_code"], "asset_code")
    asset_code_key = _require_string(value["asset_code_key"], "asset_code_key")
    if not asset_code_key or asset_code_key != normalize_asset_code(asset_code):
        raise _invalid("计划行 Asset ID 规范键不一致。")
    pristine_sha256 = _require_sha256(value["pristine_sha256"], "pristine_sha256")
    reviewed_sha256 = _require_sha256(value["reviewed_sha256"], "reviewed_sha256")
    expected_id = controlled_asset_uuid(reviewed_sha256, asset_code_key)
    if asset_id != expected_id:
        raise _invalid("计划行资产 UUID 不是确定性 UUID。")
    parent_value = value["parent_id"]
    parent_id = None if parent_value is None else _require_uuid(parent_value, "parent_id")

    commissioning_year = _require_nonnegative_int(
        value["commissioning_year"], "commissioning_year"
    )
    if commissioning_year == 0:
        raise _invalid("commissioning_year 必须是正整数。")
    snapshot_schema_version = _require_nonnegative_int(
        value["snapshot_schema_version"], "snapshot_schema_version"
    )
    if snapshot_schema_version != APPROVAL_SCHEMA_VERSION:
        raise _invalid("计划行只支持批准证据 schema version 1。")
    review_row_number = _require_nonnegative_int(
        value["review_row_number"], "review_row_number"
    )
    if review_row_number == 0:
        raise _invalid("review_row_number 必须是正整数。")
    source_value = value["source_row_numbers"]
    if not isinstance(source_value, list):
        raise _invalid("source_row_numbers 必须是数组。")
    source_rows = tuple(
        _require_nonnegative_int(item, "source_row_numbers") for item in source_value
    )
    if (
        not source_rows
        or any(item == 0 for item in source_rows)
        or any(left >= right for left, right in zip(source_rows, source_rows[1:]))
    ):
        raise _invalid("source_row_numbers 必须是严格递增的正整数数组。")
    was_duplicate = value["was_duplicate"]
    if not isinstance(was_duplicate, bool):
        raise _invalid("was_duplicate 必须是布尔值。")
    criticality = _require_string(value["criticality"], "criticality")
    if criticality not in {"A", "B", "C"}:
        raise _invalid("criticality 必须是 A、B 或 C。")
    approved_values = deepcopy(value["approved_values"])
    validate_approved_values(approved_values)
    approved_key = normalize_asset_code(
        approved_literal_text(approved_values["values"][0])
    )
    if approved_key != asset_code_key:
        raise _invalid("批准证据 Asset ID 与计划资产不一致。")
    review_note = _require_string(value["review_note"], "review_note")
    if approved_literal_text(approved_values["values"][14]) != review_note:
        raise _invalid("批准证据审核备注与计划行不一致。")

    return ControlledAssetPlanRow(
        asset_id=asset_id,
        asset_code=asset_code,
        asset_code_key=asset_code_key,
        name=_require_string(value["name"], "name"),
        model=_require_string(value["model"], "model"),
        location=_require_string(value["location"], "location"),
        commissioning_year=commissioning_year,
        owner_name=_require_string(value["owner_name"], "owner_name"),
        production_line=_require_string(value["production_line"], "production_line"),
        process=_require_string(value["process"], "process"),
        manufacturer=_require_string(value["manufacturer"], "manufacturer"),
        parent_id=parent_id,
        serial_number=_require_string(value["serial_number"], "serial_number"),
        criticality=criticality,
        commissioning_value=_require_string(
            value["commissioning_value"], "commissioning_value"
        ),
        description=_require_string(value["description"], "description"),
        model_mark=_require_string(value["model_mark"], "model_mark"),
        snapshot_schema_version=snapshot_schema_version,
        pristine_sha256=pristine_sha256,
        reviewed_sha256=reviewed_sha256,
        review_row_number=review_row_number,
        source_row_numbers=source_rows,
        was_duplicate=was_duplicate,
        approved_values=_freeze_json_value(approved_values),
        review_note=review_note,
    )


def _validate_row_graph(rows: tuple[ControlledAssetPlanRow, ...]) -> None:
    by_id = {}
    by_key = {}
    for row in rows:
        if row.asset_id in by_id or row.asset_code_key in by_key:
            raise _invalid("计划行包含重复资产。")
        by_id[row.asset_id] = row
        by_key[row.asset_code_key] = row
    state = {}

    def visit(asset_id: uuid.UUID) -> None:
        current = state.get(asset_id, 0)
        if current == 1:
            raise _invalid("计划行父资产关系形成循环。")
        if current == 2:
            return
        state[asset_id] = 1
        parent_id = by_id[asset_id].parent_id
        if parent_id is not None:
            if parent_id not in by_id or parent_id == asset_id:
                raise _invalid("计划行父资产不属于同一计划。")
            visit(parent_id)
        state[asset_id] = 2

    for row in rows:
        visit(row.asset_id)


def _plan_payload_object(
    schema_version: int,
    manifest: ControlledAssetImportManifest,
    rows: list[dict[str, object]],
    ordered_asset_id_digest: str,
) -> dict[str, object]:
    return {
        "schema_version": schema_version,
        "manifest": _manifest_to_object(manifest),
        "rows": rows,
        "ordered_asset_id_digest": ordered_asset_id_digest,
    }


def _artifact_envelope_object(
    payload: dict[str, object],
    *,
    asset_count_before: int,
    snapshot_count_before: int,
    conflicts: list[dict[str, str]],
    canonical_plan_digest: str,
    executable: bool,
) -> dict[str, object]:
    return {
        **payload,
        "asset_count_before": asset_count_before,
        "snapshot_count_before": snapshot_count_before,
        "conflicts": conflicts,
        "canonical_plan_digest": canonical_plan_digest,
        "executable": executable,
    }


def _artifact_authentication_tag(envelope: dict[str, object]) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        canonical_json_bytes(envelope),
        hashlib.sha256,
    ).hexdigest()


def assemble_controlled_asset_import_plan(
    manifest: ControlledAssetImportManifest,
    rows: tuple[ControlledAssetPlanRow, ...],
    *,
    asset_count_before: int,
    snapshot_count_before: int,
    conflicts: tuple[ControlledAssetImportConflict, ...] = (),
) -> ControlledAssetImportPlan:
    _validate_row_graph(rows)
    _validate_mapped_rows(rows)
    row_objects = [_row_to_object(row) for row in rows]
    ordered_digest = hashlib.sha256(
        canonical_json_bytes([row.asset_code_key for row in rows])
    ).hexdigest()
    payload = _plan_payload_object(
        PLANNER_SCHEMA_VERSION,
        manifest,
        row_objects,
        ordered_digest,
    )
    asset_count = _require_nonnegative_int(asset_count_before, "asset_count_before")
    snapshot_count = _require_nonnegative_int(
        snapshot_count_before, "snapshot_count_before"
    )
    conflict_values = [
        {"code": conflict.code, "message": conflict.message}
        for conflict in conflicts
    ]
    plan_digest = hashlib.sha256(canonical_json_bytes(payload)).hexdigest()
    executable = not conflicts
    envelope = _artifact_envelope_object(
        payload,
        asset_count_before=asset_count,
        snapshot_count_before=snapshot_count,
        conflicts=conflict_values,
        canonical_plan_digest=plan_digest,
        executable=executable,
    )
    return ControlledAssetImportPlan(
        schema_version=PLANNER_SCHEMA_VERSION,
        manifest=manifest,
        rows=tuple(rows),
        asset_count_before=asset_count,
        snapshot_count_before=snapshot_count,
        conflicts=tuple(conflicts),
        ordered_asset_id_digest=ordered_digest,
        canonical_plan_digest=plan_digest,
        executable=executable,
        artifact_authentication_tag=_artifact_authentication_tag(envelope),
    )


def plan_controlled_asset_import(
    preflight: ReviewedAssetPreflight,
    manifest: ControlledAssetImportManifest,
    *,
    using: str = "default",
) -> ControlledAssetImportPlan:
    conflicts = []

    def add(code: str, message: str) -> None:
        conflicts.append(ControlledAssetImportConflict(code=code, message=message))

    if preflight.issues:
        add("preflight_blocked", f"预检包含 {len(preflight.issues)} 个阻塞项。")

    if settings.DEBUG:
        add("debug_enabled", "DEBUG 模式不能生成可执行的受控导入计划。")

    expected_controls = {
        "pristine_sha256": preflight.pristine_sha256,
        "reviewed_sha256": preflight.reviewed_sha256,
        "approval_count": len(preflight.approvals),
        "duplicate_group_count": preflight.duplicate_group_count,
        "criticality_counts": preflight.criticality_counts,
        "blank_parent_count": preflight.blank_parent_count,
        "blank_serial_count": preflight.blank_serial_count,
    }
    for field_name, expected in expected_controls.items():
        if getattr(manifest, field_name) != expected:
            add("manifest_mismatch", f"执行清单控制项 {field_name} 与预检不一致。")

    configured_environment = getattr(settings, "TPM_ENVIRONMENT_ID", "")
    if configured_environment != manifest.environment_id:
        add("environment_mismatch", "部署环境标识与执行清单不一致。")

    try:
        rows = build_controlled_asset_import_payload(preflight, manifest)
    except ValidationError:
        rows = ()
        if not any(conflict.code == "preflight_blocked" for conflict in conflicts):
            add("preflight_blocked", "批准行不能组成有效的导入计划。")

    connection = connections[using]
    migration_applied = MigrationRecorder(connection).migration_qs.filter(
        app="assets",
        name="0004_controlled_asset_import",
    ).exists()
    if not migration_applied:
        add("migration_missing", "受控资产导入迁移尚未应用。")
    if connection.vendor != "postgresql":
        add("database_vendor", "受控资产导入只能在 PostgreSQL 上标记为可执行。")
    else:
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database()")
            current_database = cursor.fetchone()[0]
        if current_database != manifest.database_name:
            add("database_name_mismatch", "当前 PostgreSQL 数据库与执行清单不一致。")

    asset_manager = Asset.objects.using(using)
    snapshot_manager = AssetApprovalSnapshot.objects.using(using)
    asset_count_before = asset_manager.count()
    snapshot_count_before = snapshot_manager.count()
    candidate_keys = {
        normalize_asset_code(approval.asset_code)
        for approval in preflight.approvals
        if normalize_asset_code(approval.asset_code)
    }
    planned_keys = sorted(candidate_keys.union(row.asset_code_key for row in rows))
    candidate_ids = {
        controlled_asset_uuid(preflight.reviewed_sha256, asset_key)
        for asset_key in candidate_keys
    }
    planned_ids = sorted(candidate_ids.union(row.asset_id for row in rows), key=str)

    overlapping_keys = sorted(
        asset_manager.filter(asset_code_key__in=planned_keys).values_list(
            "asset_code_key", flat=True
        )
    )
    for asset_key in overlapping_keys:
        add("asset_id_overlap", f"批准 Asset ID 已存在：{asset_key}")
    overlapping_ids = sorted(
        str(value)
        for value in asset_manager.filter(pk__in=planned_ids).values_list("pk", flat=True)
    )
    for asset_id in overlapping_ids:
        add("asset_uuid_overlap", f"计划资产 UUID 已存在：{asset_id}")

    if migration_applied:
        run_manager = AssetApprovalImportRun.objects.using(using)
        if rows:
            provisional = assemble_controlled_asset_import_plan(
                manifest,
                rows,
                asset_count_before=asset_count_before,
                snapshot_count_before=snapshot_count_before,
            )
            if run_manager.filter(
                plan_digest=provisional.canonical_plan_digest
            ).exists():
                add("prior_plan", "该规范计划摘要已有成功导入运行。")
        hash_pairs = Q(
            pristine_sha256=preflight.pristine_sha256,
            reviewed_sha256=preflight.reviewed_sha256,
        ) | Q(
            pristine_sha256=manifest.pristine_sha256,
            reviewed_sha256=manifest.reviewed_sha256,
        )
        if run_manager.filter(hash_pairs).exists():
            add("prior_hash_pair", "该工作簿哈希对已有成功导入运行。")

    reviewed_hashes = {preflight.reviewed_sha256, manifest.reviewed_sha256}
    if snapshot_manager.filter(reviewed_sha256__in=reviewed_hashes).exists():
        add("prior_snapshot", "已有批准快照使用同一审核工作簿哈希。")

    return assemble_controlled_asset_import_plan(
        manifest,
        rows,
        asset_count_before=asset_count_before,
        snapshot_count_before=snapshot_count_before,
        conflicts=tuple(conflicts),
    )


def parse_controlled_asset_import_plan(content: bytes) -> ControlledAssetImportPlan:
    value = _parse_json_object(content)
    expected = {
        "schema_version",
        "manifest",
        "rows",
        "asset_count_before",
        "snapshot_count_before",
        "conflicts",
        "ordered_asset_id_digest",
        "canonical_plan_digest",
        "executable",
        "artifact_authentication_tag",
    }
    _require_exact_keys(value, expected, "导入计划")
    schema_version = _require_nonnegative_int(value["schema_version"], "schema_version")
    if schema_version != PLANNER_SCHEMA_VERSION:
        raise _invalid("只支持导入计划 schema version 1。")
    manifest = _manifest_from_object(value["manifest"])

    rows_value = value["rows"]
    if not isinstance(rows_value, list):
        raise _invalid("rows 必须是数组。")
    rows = tuple(_row_from_object(item, manifest) for item in rows_value)
    _validate_row_graph(rows)
    _validate_mapped_rows(rows)

    conflicts_value = value["conflicts"]
    if not isinstance(conflicts_value, list):
        raise _invalid("conflicts 必须是数组。")
    conflicts = []
    for item in conflicts_value:
        if not isinstance(item, dict):
            raise _invalid("冲突条目必须是对象。")
        _require_exact_keys(item, {"code", "message"}, "冲突条目")
        if not isinstance(item["code"], str) or not item["code"]:
            raise _invalid("冲突代码不能为空。")
        if not isinstance(item["message"], str):
            raise _invalid("冲突消息必须是字符串。")
        conflicts.append(
            ControlledAssetImportConflict(code=item["code"], message=item["message"])
        )

    ordered_digest = _require_sha256(
        value["ordered_asset_id_digest"], "ordered_asset_id_digest"
    )
    expected_ordered_digest = hashlib.sha256(
        canonical_json_bytes([row.asset_code_key for row in rows])
    ).hexdigest()
    if ordered_digest != expected_ordered_digest:
        raise _invalid("有序资产 ID 摘要与计划行不一致。")
    plan_digest = _require_sha256(value["canonical_plan_digest"], "canonical_plan_digest")
    payload = _plan_payload_object(schema_version, manifest, rows_value, ordered_digest)
    expected_digest = hashlib.sha256(canonical_json_bytes(payload)).hexdigest()
    if plan_digest != expected_digest:
        raise _invalid("计划规范摘要不匹配。")
    executable = value["executable"]
    if not isinstance(executable, bool):
        raise _invalid("executable 必须是布尔值。")
    if executable != (not conflicts):
        raise _invalid("executable 与冲突状态不一致。")

    asset_count_before = _require_nonnegative_int(
        value["asset_count_before"], "asset_count_before"
    )
    snapshot_count_before = _require_nonnegative_int(
        value["snapshot_count_before"], "snapshot_count_before"
    )
    authentication_tag = _require_sha256(
        value["artifact_authentication_tag"], "artifact_authentication_tag"
    )
    envelope = _artifact_envelope_object(
        payload,
        asset_count_before=asset_count_before,
        snapshot_count_before=snapshot_count_before,
        conflicts=[
            {"code": conflict.code, "message": conflict.message}
            for conflict in conflicts
        ],
        canonical_plan_digest=plan_digest,
        executable=executable,
    )
    if not hmac.compare_digest(
        authentication_tag,
        _artifact_authentication_tag(envelope),
    ):
        raise _invalid("计划工件认证标签不匹配。")

    return ControlledAssetImportPlan(
        schema_version=schema_version,
        manifest=manifest,
        rows=rows,
        asset_count_before=asset_count_before,
        snapshot_count_before=snapshot_count_before,
        conflicts=tuple(conflicts),
        ordered_asset_id_digest=ordered_digest,
        canonical_plan_digest=plan_digest,
        executable=executable,
        artifact_authentication_tag=authentication_tag,
    )


def serialize_controlled_asset_import_plan(plan: ControlledAssetImportPlan) -> bytes:
    row_objects = [_row_to_object(row) for row in plan.rows]
    payload = _plan_payload_object(
        plan.schema_version,
        plan.manifest,
        row_objects,
        plan.ordered_asset_id_digest,
    )
    if hashlib.sha256(canonical_json_bytes(payload)).hexdigest() != plan.canonical_plan_digest:
        raise _invalid("计划规范摘要不匹配。")
    value = _artifact_envelope_object(
        payload,
        asset_count_before=plan.asset_count_before,
        snapshot_count_before=plan.snapshot_count_before,
        conflicts=[
            {"code": conflict.code, "message": conflict.message}
            for conflict in plan.conflicts
        ],
        canonical_plan_digest=plan.canonical_plan_digest,
        executable=plan.executable,
    )
    if not hmac.compare_digest(
        plan.artifact_authentication_tag,
        _artifact_authentication_tag(value),
    ):
        raise _invalid("计划工件认证标签不匹配。")
    value["artifact_authentication_tag"] = plan.artifact_authentication_tag
    return canonical_json_bytes(value)
