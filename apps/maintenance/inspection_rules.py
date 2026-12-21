"""Inspection drafts accept a strict subset of the maintenance rule vocabulary."""

from .checklist_catalog import ChecklistCadence
from .trigger_rules import Assessment, TriggerChange, assess, invalid, validate_change


def _inspection_only(result: Assessment) -> Assessment:
    if dict(result.values).get("rule") not in (None, "calendar", "shift", "condition", "manufacturer"):
        raise invalid("rule")
    return result


def assess_inspection(cadence: ChecklistCadence, values: dict) -> Assessment:
    return _inspection_only(assess(cadence, values))


def validate_inspection(
    cadence: ChecklistCadence, change: TriggerChange, previous: dict, *, needs_confirmation: bool,
) -> Assessment:
    return _inspection_only(validate_change(cadence, change, previous, needs_confirmation=needs_confirmation))
