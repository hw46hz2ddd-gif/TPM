"""Compare independently verified facts. Never build a submission from the live draft."""

from dataclasses import dataclass
from itertools import zip_longest

from .activation_baseline import Baseline
from .activation_items import LABELS
from .applicability_results import Status
from .asset_plan_readiness import DraftFacts
from .checklist_catalog import task_key
from .readiness_results import ReadinessRow
from .simulation_snapshot import FrozenRow, Snapshot
from .trigger_rules import FIELDS, encode


@dataclass(frozen=True)
class Cell:
    value: object
    status: str = "已填"


@dataclass(frozen=True)
class Delta:
    key: str
    path: str
    label: str
    old: Cell
    new: Cell
    comparable: bool = True


@dataclass(frozen=True)
class Business:
    changes: tuple[Delta, ...] = ()
    statuses: tuple[Delta, ...] = ()
    impacts: tuple[Delta, ...] = ()
    complete: bool = False
    issues: tuple[str, ...] = ()
    pairs: tuple[tuple[str | None, str | None], ...] = ()


NO_ROW = Cell(None, "无对应项")
STEP_LABELS = {"action": "动作", "standard": "标准", "pass_criteria": "合格判定", "result_requirement": "结果要求"}


def _task_fields(key: str, old: FrozenRow, new: ReadinessRow):
    left, right = old.source, new.item.source
    a, b = left.source.item, right.source.item
    for path, label in (("description_cn", "中文描述"), ("responsible", "责任"), ("cadence", "频次")):
        if getattr(a, path) != getattr(b, path):
            yield Delta(key, path, label, Cell(getattr(a, path)), Cell(getattr(b, path)))
    if left.acceptance != right.acceptance:
        yield Delta(key, "acceptance", "验收要求", Cell(left.acceptance), Cell(right.acceptance))
    for i, (before, after) in enumerate(zip_longest(left.steps, right.steps), 1):
        for name, label in STEP_LABELS.items():
            origin = Cell(getattr(before, name)) if before else NO_ROW
            current = Cell(getattr(after, name)) if after else NO_ROW
            if origin != current:
                yield Delta(key, f"steps[{i}].{name}", f"第{i}步{label}", origin, current)
    pending = new.item.status == Status.PENDING
    for name, label in (("status", "适用性"), ("note", "判断说明")):
        before, after = getattr(old.judgment, name), getattr(new.item, name)
        if before != after:
            yield Delta(key, name, label, Cell(before), Cell(after, "待判断" if pending else "已填"), not pending)


def _state(row, cleared):
    if row.item.status == Status.PENDING:
        return "待判断"
    if row.item.status == Status.EXCLUDED:
        return "不适用"
    if row.state == "unverified":
        return "来源损坏"
    if cleared:
        return "已清空"
    if row.state == "reconfirm_required":
        return "待重确认"
    return "未填" if row.missing else "已填"


def _meaning(values, field):
    rule = values.get("rule")
    if rule == "manufacturer" and field not in FIELDS["manufacturer"]:
        rule = values.get("underlying")
    if field in ("threshold", "baseline"):
        return "counter", values.get("unit")
    if field == "source":
        return "signal" if rule == "condition" else "counter"
    return field


def _parameters(key, old, new, status):
    before = dict(old.config.values) if old.config else {}
    after = dict(new.values) if status not in ("待判断", "不适用", "来源损坏") else {}
    left, right = encode(before, compare=True), encode(after, compare=True)
    changed_role = old.source.source.item.responsible != new.item.source.source.item.responsible
    for path, label in LABELS.items():
        if path not in before and path not in after and path not in new.missing:
            continue
        comparable = (path in before and path in after and not changed_role
                      and _meaning(before, path) == _meaning(after, path))
        if comparable and left[path] == right[path]:
            continue
        origin = Cell(before[path]) if path in before else Cell(None, "不适用")
        if path in after:
            current = Cell(after[path], "待重确认" if status == "待重确认" else "已填")
        elif status in ("待判断", "不适用", "来源损坏", "已清空"):
            current = Cell(None, status)
        elif path in new.missing or (before.get("rule") == after.get("rule")
                                     and before.get("underlying") == after.get("underlying")):
            current = Cell(None, "未填")
        else:
            current = Cell(None, "不适用")
        yield Delta(key, path, label, origin, current, comparable)


def _impacts(key, before, after):
    for code in dict.fromkeys((*before, *after)):
        if (code in before) != (code in after):
            yield Delta(key, code, "外部待核", Cell("待核" if code in before else "不适用"),
                        Cell("待核" if code in after else "不适用"))


def _exemption(facts: DraftFacts, snapshot: Snapshot, changes, statuses):
    old, new = snapshot.exemption, facts.report.exemption
    if old.state != new.state:
        statuses.append(Delta("", "exemption.state", "维护豁免状态", Cell(old.state), Cell(new.state)))
    record = facts.exemption.current
    if old.state != "recorded" and not record:
        return
    keys = {r.plan_item_id: r.task_key for r in snapshot.rows}
    old_keys = tuple(sorted(keys[pk] for pk in old.excluded))
    new_keys = tuple(sorted(task_key(i.source.source.item.task_id) for i in record.excluded)) if record else ()
    missing = {"damaged": "来源损坏", "reconfirm_required": "待重确认", "template_replaced": "须重选"}
    status = missing.get(new.state, "未填" if new.eligible else "不适用")
    for path, label, before, after in (
        ("reason", "豁免理由", old.reason, new.reason),
        ("reference", "豁免依据", old.reference, new.reference),
        ("excluded", "覆盖任务", old_keys, new_keys),
    ):
        left = Cell(before) if old.state == "recorded" else Cell(None, "不适用")
        right = Cell(after) if record else Cell(None, status)
        if left != right:
            changes.append(Delta("", "exemption." + path, label, left, right, left.status == right.status))


def compare_fields(facts: DraftFacts, baseline: Baseline) -> Business:
    snap, report = baseline.snapshot, facts.report
    if not snap:
        return Business()
    if snap.header.asset.id != report.asset.id:
        return Business(issues=("设备归属无法核实",))
    if not report.rows:
        return Business(issues=("本稿清单无法核实",))
    previous = {r.task_key: r for r in snap.rows}
    live = {task_key(r.item.source.source.item.task_id): r for r in report.rows}
    if (len(previous) != len(snap.rows) or len(live) != len(report.rows) or "" in live
            or any(task_key(r.source.source.item.task_id) != r.task_key for r in snap.rows)):
        return Business(issues=("任务身份无法核实",))

    cleared = {c.plan_item_id for c in facts.last if c.action == "clear"}
    changes, statuses, impacts, pairs = [], [], [], []
    complete = not report.problems and not report.exemption.action
    for key in dict.fromkeys((*live, *previous)):
        old, new = previous.get(key), live.get(key)
        pairs.append((old.source.source.item.task_id if old else None,
                      new.item.source.source.item.task_id if new else None))
        state = _state(new, new.item.plan_item_id in cleared) if new else None
        if state not in (None, "已填", "不适用"):
            complete = False
        if not old:
            changes.append(Delta(key, "added", "新增项目", NO_ROW, Cell(new, state)))
        elif not new:
            changes.append(Delta(key, "removed", "取消勾选", Cell(old), NO_ROW))
        else:
            changes.extend(_task_fields(key, old, new))
            changes.extend(_parameters(key, old, new, state))
            prior = "已填" if old.config else "不适用"
            if prior != state:
                statuses.append(Delta(key, "configuration", "配置状态", Cell(prior), Cell(state)))
        if state not in ("来源损坏", "待判断"):
            impacts.extend(_impacts(key, old.external if old else (), new.external if new else ()))
    _exemption(facts, snap, changes, statuses)
    complete = complete and all(delta.comparable for delta in changes)
    return Business(tuple(changes), tuple(statuses), tuple(impacts), complete, pairs=tuple(pairs))
