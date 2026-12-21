"""Compare evidenced fields only. Normalization cannot establish an old rule."""

from dataclasses import dataclass

from django.core.exceptions import ValidationError

from . import trigger_rules
from .checklist_catalog import ChecklistCadence, ChecklistResponsible
from .inspection_rules import assess_inspection
from .legacy_rows import Issue, PreparedRow
from .readiness_results import ReadinessRow


@dataclass(frozen=True)
class LegacyParameters:
    values: tuple[tuple[str, object], ...]
    explicit: frozenset[str]
    missing: tuple[str, ...]
    issues: tuple[Issue, ...]
    comparable: bool


@dataclass(frozen=True)
class Difference:
    field: str
    before: object
    after: object


def _invalid(name):
    return Issue("invalid_parameter", f"parameters.{name}", "请核对参数的类型、取值和所属规则")


def _defer(data, names, issues):
    """Check individual values without inferring the unselected branch."""
    clean = {}
    for name in sorted(data.keys() & names):
        try:
            clean[name] = trigger_rules._value(name, data.pop(name))
        except ValidationError as exc:
            if getattr(exc, "code", None) != "invalid_trigger":
                raise
            issues.append(_invalid(name))
    if clean.get("unit") == "starts":
        for field in ("threshold", "baseline"):
            if field in clean and clean[field] != clean[field].to_integral_value():
                issues.append(_invalid(field))
    return clean


def _unselected(row, data, missing, issues):
    allowed = set().union(*trigger_rules.FIELDS.values(), {"rule"})
    clean = _defer(data, allowed, issues)
    issues.extend(_invalid(k) for k in data)
    rule = clean.get("rule")
    if rule and (rule not in trigger_rules.FIELDS or (
        row.responsible == ChecklistResponsible.OPERATOR and rule in ("runtime", "dual")
    )):
        issues.append(_invalid("rule"))
    if not rule and row.cadence == ChecklistCadence.OTHER:
        missing += ("rule",)
    if rule == "manufacturer" and "underlying" not in clean:
        missing += ("underlying",)
    return LegacyParameters(row.values, frozenset(), missing, tuple(issues), False)


def assess_legacy(row: PreparedRow) -> LegacyParameters:
    issues = [i for i in row.issues if i.path == "parameters" or i.path.startswith("parameters.")]
    missing = tuple(k for k in ("responsible", "cadence") if getattr(row, k) is None)
    data = dict(row.values)
    if missing or (row.cadence == ChecklistCadence.OTHER and "rule" not in data):
        return _unselected(row, data, missing, issues)

    inspection = row.responsible == ChecklistResponsible.OPERATOR
    assess = assess_inspection if inspection else trigger_rules.assess
    fixed = row.cadence != ChecklistCadence.OTHER
    rule = data.get("rule")
    if isinstance(rule, str) and rule.strip() == "manufacturer" and "underlying" not in data:
        lower = set().union(*(trigger_rules.FIELDS[k] for k in ("calendar", "shift", "condition")))
        _defer(data, lower, issues)
    if fixed and not inspection and "rule" not in data:
        _defer(data, set(trigger_rules.RUNTIME), issues)

    # Strip only the reported invalid field from the validation copy so
    # unrelated valid fields and independently knowable gaps remain visible.
    while True:
        try:
            assessed = assess(row.cadence, data)
            break
        except ValidationError as exc:
            if getattr(exc, "code", None) != "invalid_trigger":
                raise
            name = exc.params["path"]
            issues.append(_invalid(name))
            if name not in data or name == "rule":
                return LegacyParameters(row.values, frozenset(), ("rule",), tuple(issues), False)
            del data[name]

    explicit = set(data)
    missing = assessed.missing
    comparable = not issues
    if fixed:
        explicit.add("frequency")
        if "rule" not in data and not inspection:
            missing = ("rule", *missing)
            issues.append(Issue("runtime_unknown", "parameters.rule", "旧资料未明确是否叠加运行量"))
    values = tuple((k, v) for k, v in assessed.values if k in explicit)
    return LegacyParameters(values, frozenset(explicit), missing, tuple(issues), comparable)


def draft_parameters(row: ReadinessRow) -> LegacyParameters:
    return LegacyParameters(row.values, frozenset(dict(row.values)), row.missing, (),
                            row.state in ("empty", "partial", "filled"))


def _common_fields(a, b):
    left, right = a.get("rule", "calendar"), b.get("rule", "calendar")
    fields = {"rule"}
    if left == right:
        fields.update(trigger_rules.FIELDS.get(left, ()))
        if left == "manufacturer" and a.get("underlying") == b.get("underlying"):
            fields.update(trigger_rules.FIELDS.get(a.get("underlying"), ()))
    elif {left, right} == {"calendar", "dual"}:
        fields.update(trigger_rules.FIELDS["calendar"])
    elif {left, right} == {"runtime", "dual"}:
        fields.update(trigger_rules.RUNTIME)
    if not a.get("unit") or a["unit"] != b.get("unit"):
        fields.difference_update(("baseline", "threshold"))
    return fields


def _encoded(values):
    encoded = trigger_rules.encode(dict(values), compare=True)
    return {k: tuple(v) if isinstance(v, list) else v for k, v in encoded.items()}


def compare_parameters(left: LegacyParameters, right: LegacyParameters) -> tuple[Difference, ...]:
    if not left.comparable or not right.comparable:
        return ()
    a, b = _encoded(left.values), _encoded(right.values)
    common = left.explicit & right.explicit & _common_fields(a, b)
    return tuple(Difference(k, a[k], b[k]) for k in sorted(common) if a[k] != b[k])
