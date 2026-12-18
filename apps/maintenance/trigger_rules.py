"""Validate only supplied draft parameters. Missing inputs never imply an operational default."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.core.exceptions import ValidationError
from django.utils.timezone import is_aware

from .checklist_catalog import ChecklistCadence


@dataclass(frozen=True)
class Assessment:
    values: tuple[tuple[str, object], ...]
    missing: tuple[str, ...]
    external: tuple[str, ...]


FREQUENCIES = ("hourly", "daily", "weekly", "biweekly", "monthly", "bimonthly", "quarterly", "semiannual", "annual")
TIME = ("first_due", "basis", "calendar")
RUNTIME = ("unit", "threshold", "baseline", "sampled_at", "source")
MES = ("mes_mapping", "freshness", "counter_reset")
FIELDS = {
    "runtime": RUNTIME,
    "dual": ("frequency", *TIME, *RUNTIME),
    "calendar": ("frequency", *TIME),
    "shift": (*TIME, "shift", "shift_basis"),
    "condition": ("signal", "source", "condition", "reset"),
    "manufacturer": ("model", "document", "revision", "page", "underlying"),
}
EXTERNAL = {
    "runtime": MES,
    "dual": ("calendar", *MES),
    "calendar": ("calendar",),
    "shift": ("calendar", "schedule", "overnight"),
    "condition": ("signal",),
    "manufacturer": ("document",),
}


def invalid(path):
    return ValidationError("请核对触发参数 %(path)s。", code="invalid_trigger", params={"path": path})


def _value(name, value):
    if name in ("threshold", "baseline"):
        if type(value) not in (int, Decimal) or not Decimal(value).is_finite() or value < 0:
            raise invalid(name)
        if name == "threshold" and not value:
            raise invalid(name)
        return Decimal(value)
    if name in ("first_due", "sampled_at"):
        if not isinstance(value, datetime) or not is_aware(value):
            raise invalid(name)
        # An aware local time can still fall inside a daylight-saving gap.
        # Require the exact persisted offset and local time to round-trip before appending.
        decode(encode({name: value}))
        return value
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise invalid(name)
    value = value.strip()
    if name == "frequency" and value not in FREQUENCIES:
        raise invalid(name)
    if name == "unit" and value not in ("hours", "starts"):
        raise invalid(name)
    return value


def assess(cadence: ChecklistCadence, values: dict) -> Assessment:
    if not isinstance(values, dict):
        raise invalid("values")
    clean = {k: _value(k, v) for k, v in values.items()}
    if clean.get("unit") == "starts":
        for field in ("threshold", "baseline"):
            if field in clean and clean[field] != clean[field].to_integral_value():
                raise invalid(field)
    if cadence != ChecklistCadence.OTHER:
        if clean.setdefault("rule", "calendar") not in ("calendar", "dual"):
            raise invalid("rule")
        if clean.setdefault("frequency", str(cadence)) != cadence:
            raise invalid("frequency")
    rule = clean.get("rule")
    if not clean:
        return Assessment((), ("rule",), ())
    if rule not in FIELDS:
        raise invalid("rule")
    fields, external = FIELDS[rule], EXTERNAL[rule]
    if rule == "manufacturer" and "underlying" in clean:
        kind = clean["underlying"]
        if kind not in ("calendar", "shift", "condition"):
            raise invalid("underlying")
        fields += FIELDS[kind]
        external += EXTERNAL[kind]
    for key in clean:
        if key != "rule" and key not in fields:
            raise invalid(key)
    return Assessment(tuple(sorted(clean.items())), tuple(f for f in fields if f not in clean), external)


@dataclass(frozen=True)
class TriggerChange:
    plan_item_id: int
    action: str
    values: dict
    remove: tuple[str, ...] = ()


def encode(values, *, compare=False):
    data = {}
    for key, value in values.items():
        if isinstance(value, datetime):
            value = [value.isoformat(), getattr(value.tzinfo, "key", None)]
        elif not compare and type(value) in (int, Decimal):
            value = str(value)
        data[key] = value
    return data


def decode(data):
    """Decode persisted primitives only, never coerce a caller's untyped numeric strings."""
    if not isinstance(data, dict):
        raise invalid("values")
    values = data.copy()
    for key, raw in data.items():
        try:
            if key in ("first_due", "sampled_at"):
                if not isinstance(raw, list):
                    raise invalid(key)
                stamp, zone = raw
                value = datetime.fromisoformat(stamp)
                if not is_aware(value):
                    raise invalid(key)
                if zone is not None:
                    value = value.astimezone(ZoneInfo(zone))
                values[key] = value
            elif key in ("threshold", "baseline"):
                if not isinstance(raw, str):
                    raise invalid(key)
                values[key] = Decimal(raw)
        except (TypeError, ValueError, InvalidOperation, OverflowError, ZoneInfoNotFoundError):
            raise invalid(key) from None
    for key, encoded in encode(values).items():
        if encoded != data[key]:
            raise invalid(key)
    return values


def validate_change(cadence, change: TriggerChange, previous: dict, *, needs_confirmation: bool) -> Assessment:
    if not isinstance(change.values, dict):
        raise invalid("values")
    if not isinstance(change.remove, (tuple, list)):
        raise invalid("remove")
    if change.action == "clear":
        if not previous or change.values or change.remove:
            raise invalid("action")
        return assess(cadence, {})
    if change.action != ("reconfirm" if needs_confirmation else "save"):
        raise invalid("action")
    if previous.get("rule") == "dual" and "rule" not in change.values:
        raise invalid("rule")
    result = assess(cadence, change.values)
    current = dict(result.values)
    if result.values == assess(cadence, {}).values:
        raise invalid("values")
    if (not all(isinstance(k, str) for k in change.remove)
            or sorted(change.remove) != sorted(previous.keys() - current.keys())):
        raise invalid("remove")
    if not needs_confirmation and encode(previous, compare=True) == encode(current, compare=True):
        raise invalid("values")
    return result
