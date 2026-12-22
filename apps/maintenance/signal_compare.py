"""Compare one plan item against immutable candidate evidence."""

from dataclasses import dataclass

from .signal_catalog import Catalog
from .signal_input import clean
from .signal_items import SignalItem
from .signal_lookup import Matches, lookup_signals


@dataclass(frozen=True)
class FieldEvidence:
    field: str
    position: int
    plan: object
    candidate: object
    state: str


@dataclass(frozen=True)
class Finding:
    code: str
    rank: int
    positions: tuple[int, ...]
    reason: str
    advice: str


@dataclass(frozen=True)
class SignalResult:
    item: SignalItem
    matches: Matches | None
    fields: tuple[FieldEvidence, ...]
    findings: tuple[Finding, ...]
    rank: int
    conclusion: str

    @property
    def ownership_advice(self) -> str | None:
        if self.rank == 12:
            return f"请核实未注明任务编号的规则是否适用于任务 {self.item.gap.task_id}"
        return None


_CONCLUSIONS = {
    1: "未具备试核条件",
    2: "指定任务规则冲突",
    3: "指定任务规则原文有差异",
    4: "未归属规则歧义或可能影响",
    5: "残缺或异常记录可能影响",
    6: "计划所需字段不完整",
    7: "候选规则资料不完整",
    8: "来源或名称有差异线索",
    9: "信号存在，缺当前任务资料",
    10: "未找到对应信号",
    11: "未指定任务的唯一规则原文有差异",
    12: "规则相符，任务归属未明确",
    13: "任务规则相符",
}
_LABELS = {"signal": "信号名称", "source": "信号来源", "condition": "触发条件", "reset": "复位依据"}


def _state(plan, candidate):
    if plan is None:
        return "both_missing" if candidate is None else "plan_missing"
    if candidate is None:
        return "candidate_missing"
    return "same" if plan == candidate else "different"


def _evidence(item, matches):
    plan = dict(item.gap.values)
    rules = matches.direct + matches.untagged
    relevant = {r.position for r in rules}
    rows = sorted(rules + matches.near_source + matches.near_name, key=lambda row: row.position)
    for row in rows:
        raw = dict(row.raw)
        for field in (_LABELS if row.position in relevant else ("signal", "source")):
            value = plan.get(field)
            state = _state(clean(value), getattr(row, field))
            yield FieldEvidence(field, row.position, value, raw[field], state)


def _location(matches):
    for row in matches.possible:
        yield Finding("interference", 5, (row.position,), "无法排除异常记录影响",
                      "核实设备编号、信号来源、名称和任务编号")
    if matches.exact:
        if len(matches.other) == len(matches.exact):
            yield Finding("task_missing", 9, tuple(r.position for r in matches.other),
                          _CONCLUSIONS[9], "补充当前任务的规则资料")
        return
    for field, rows in (("signal", matches.near_name), ("source", matches.near_source)):
        for row in rows:
            label = _LABELS[field]
            yield Finding(field + "_difference", 8, (row.position,), f"{label}与计划不同",
                          f"核对设备上实际使用的{label}")
    if not (matches.near_name or matches.near_source or matches.possible):
        yield Finding("signal_missing", 10, (), _CONCLUSIONS[10], "补充该设备对应信号的记录")


def _ownership(item, catalog, matches, untagged):
    for conflict in catalog.conflicts:
        if conflict.key == item.key and conflict.owner_key == item.owner_key:
            labels = "、".join(_LABELS[field] for field in conflict.conflicting_fields)
            yield Finding("conflict", 2, conflict.positions, f"指定任务的{labels}有冲突",
                          f"逐行核实指定任务的{labels}原文")

    if not untagged:
        return
    positions = [p for rule in untagged for p in rule.positions]
    if len(untagged) > 1:
        reason = "存在多套完整未标规则"
    else:
        rule = untagged[0]
        differing = [r.position for r in matches.direct
                     if r.condition not in (None, rule.condition) or r.reset not in (None, rule.reset)]
        if not differing:
            return
        positions.extend(differing)
        reason = "未标规则与指定任务的可读字段不同"
    yield Finding("ambiguity", 4, tuple(sorted(positions)), reason, "逐行确认未标规则适用的任务编号")


def _rules(matches, fields, untagged):
    direct = {r.position for r in matches.direct}
    unique = set(untagged[0].positions) if len(untagged) == 1 else set()
    for f in fields:
        if f.field in ("signal", "source"):
            continue
        label = _LABELS[f.field]
        if f.state in ("candidate_missing", "both_missing"):
            yield Finding("candidate_missing", 7, (f.position,), f"候选缺少{label}", f"补齐本行{label}原文")
        if f.state != "different":
            continue
        if f.position in direct:
            rank = 3
        elif not direct and f.position in unique:
            rank = 11
        else:
            continue
        yield Finding(f.field + "_difference", rank, (f.position,), f"{label}与计划不同",
                      f"核实任务归属和{label}原文")


def _prerequisites(item, catalog):
    if not catalog.prepared.header.valid:
        yield Finding("header_invalid", 1, (), "候选清单表头无效", "核实清单标识、版本和来源")
    if not item.asset_valid:
        yield Finding("asset_invalid", 1, (), "设备编号不可用", "核实当前设备台账编号")
    if item.reconfirm:
        yield Finding("reconfirm", 1, (), "状态条件待重确认", "按最新适用性重新确认状态条件")
    for field in item.missing:
        label = _LABELS[field]
        yield Finding("plan_missing", 6, (), f"计划缺少{label}", f"核实并补齐计划的{label}")


def compare_signal(item: SignalItem, catalog: Catalog) -> SignalResult:
    findings = list(_prerequisites(item, catalog))
    matches = None
    fields = ()
    if item.key is not None and not any(f.rank == 1 for f in findings):
        matches = lookup_signals(catalog, key=item.key, owner_key=item.owner_key)
        fields = tuple(_evidence(item, matches))
        untagged = next((g.rules for g in catalog.groups
                         if g.key == item.key and g.owner_key is None), ())
        findings.extend(_ownership(item, catalog, matches, untagged))
        findings.extend(_location(matches))
        findings.extend(_rules(matches, fields, untagged))
    findings.sort(key=lambda f: (f.rank, f.positions))
    if findings:
        rank = findings[0].rank
    else:
        # Missing or differing rule fields would already have produced findings.
        rank = 13 if matches.direct else 12
    return SignalResult(item, matches, fields, tuple(findings), rank, _CONCLUSIONS[rank])
