from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError


APPROVAL_SCHEMA_VERSION = 1
APPROVAL_HEADERS_V1 = (
    "批准_Asset ID",
    "批准_父资产 ID",
    "批准_设备名称",
    "批准_型号",
    "批准_制造商",
    "批准_序列号",
    "批准_投用日期",
    "批准_关键度",
    "批准_个人责任人",
    "批准_位置",
    "批准_描述",
    "批准_型号标记",
    "批准_生产线",
    "批准_工序",
    "审核备注",
)


def _plain_decimal(value: Decimal) -> str:
    if not value.is_finite():
        raise ValidationError("批准值必须是有限数值。")
    return format(value, "f")


def _serialize_approved_literal(value: object) -> dict[str, object]:
    if value is None:
        return {"type": "blank", "value": None}
    if isinstance(value, str):
        return {"type": "string", "value": value}
    if isinstance(value, bool):
        return {"type": "boolean", "value": value}
    if isinstance(value, int):
        return {"type": "integer", "value": value}
    if isinstance(value, datetime):
        return {"type": "datetime", "value": value.isoformat()}
    if isinstance(value, date):
        return {"type": "date", "value": value.isoformat()}
    if isinstance(value, Decimal):
        return {"type": "decimal", "value": _plain_decimal(value)}
    if isinstance(value, float):
        return {
            "type": "decimal",
            "value": _plain_decimal(Decimal(str(value))),
        }
    raise ValidationError("批准值类型不受支持。")


def approved_literal_text(entry: dict[str, object]) -> str:
    if entry["type"] == "blank":
        return ""
    return str(entry["value"]).strip()


def normalize_approved_text(value: object) -> str:
    return approved_literal_text(_serialize_approved_literal(value))


def serialize_approved_values(values: tuple[object, ...]) -> dict[str, object]:
    if len(values) != len(APPROVAL_HEADERS_V1):
        raise ValidationError("批准值数量与 Version 1 表头不一致。")
    return {
        "headers": list(APPROVAL_HEADERS_V1),
        "values": [_serialize_approved_literal(value) for value in values],
    }


def validate_approved_values(payload: object) -> None:
    if not isinstance(payload, dict) or set(payload) != {"headers", "values"}:
        raise ValidationError("批准值载荷结构不正确。")
    if payload["headers"] != list(APPROVAL_HEADERS_V1):
        raise ValidationError("批准值表头不是 Version 1 固定表头。")
    values = payload["values"]
    if not isinstance(values, list) or len(values) != len(APPROVAL_HEADERS_V1):
        raise ValidationError("批准值数量与 Version 1 表头不一致。")

    for entry in values:
        if not isinstance(entry, dict) or set(entry) != {"type", "value"}:
            raise ValidationError("批准值条目结构不正确。")
        value_type = entry["type"]
        value = entry["value"]
        if value_type == "blank":
            valid = value is None
        elif value_type == "string":
            valid = isinstance(value, str)
        elif value_type == "integer":
            valid = isinstance(value, int) and not isinstance(value, bool)
        elif value_type == "boolean":
            valid = isinstance(value, bool)
        elif value_type == "decimal":
            valid = isinstance(value, str) and "e" not in value.lower()
            if valid:
                try:
                    decimal_value = Decimal(value)
                except InvalidOperation:
                    valid = False
                else:
                    valid = decimal_value.is_finite() and format(decimal_value, "f") == value
        elif value_type == "date":
            valid = isinstance(value, str)
            if valid:
                try:
                    valid = date.fromisoformat(value).isoformat() == value
                except ValueError:
                    valid = False
        elif value_type == "datetime":
            valid = isinstance(value, str) and "T" in value
            if valid:
                try:
                    valid = datetime.fromisoformat(value).isoformat() == value
                except ValueError:
                    valid = False
        else:
            valid = False
        if not valid:
            raise ValidationError("批准值条目的类型或值不正确。")


def normalize_commissioning_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, bool):
        raise ValidationError("投用值不能是布尔值。")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (Decimal, float)):
        try:
            decimal_value = value if isinstance(value, Decimal) else Decimal(str(value))
        except (InvalidOperation, ValueError) as exc:
            raise ValidationError("投用值必须是有限数值。") from exc
        if not decimal_value.is_finite():
            raise ValidationError("投用值必须是有限数值。")
        rendered = format(decimal_value, "f")
        if "." in rendered:
            rendered = rendered.rstrip("0").rstrip(".")
        return rendered
    raise ValidationError("投用值类型不受支持。")
