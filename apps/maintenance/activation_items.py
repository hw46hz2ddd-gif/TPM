"""Explain verified draft requirements without resolving any external dependency."""

from dataclasses import dataclass

from .applicability_results import Status
from .readiness_results import ReadinessRow
from .selection_comparison import SelectionSource

LABELS = {
    "rule": "实际触发规则", "frequency": "实际频次", "first_due": "首个到期时点和时区",
    "basis": "首期依据", "calendar": "工厂日历引用", "shift": "班次", "shift_basis": "班次依据",
    "signal": "设备信号", "source": "采集来源", "condition": "触发判断条件", "reset": "解除或重置依据",
    "model": "适用机型", "document": "厂家文件", "revision": "文件版本", "page": "页码",
    "underlying": "底层触发规则", "unit": "运行量单位", "threshold": "正增量阈值",
    "baseline": "基准读数", "sampled_at": "采集时点和时区",
}

# Evidence, affected fields and the consequence of an unverified dependency.
CHECKS = {
    "calendar": ("工厂日历", ("calendar",), "无法确认适用工作日",
                 "适用的工厂日历版本、首期覆盖期、时区、调休和特殊工作日依据"),
    "schedule": ("排班", ("shift", "shift_basis"), "班名和执行依据尚未与实际排班核对",
                 "适用班表版本、班次起止和覆盖范围"),
    "overnight": ("跨夜归属", ("shift", "shift_basis"), "班次所属工厂日未经核实",
                  "跨日归属规则或确认不跨日的排班依据"),
    "signal": ("信号", ("signal", "source", "condition", "reset"), "无法识别真实触发和解除",
               "设备与信号来源的对应、有效判断及复位条件"),
    "document": ("厂家文件", ("document", "model", "revision", "page"), "无法确认厂家要求适用于本机",
                 "适用机型、厂家文件版本及对应页码"),
    "mes_mapping": ("计数器映射", ("source", "unit"), "错表或单位不符会误判运行量",
                    "设备、MES 计数器和单位的映射依据"),
    "freshness": ("采集时效", ("sampled_at", "source"), "过期读数无法反映实际运行量",
                  "采集记录和可接受时效规则"),
    "counter_reset": ("归零衔接", ("baseline", "source"), "归零或换表可能造成错误增量",
                      "归零或换表前后的基准衔接记录"),
}


@dataclass(frozen=True, kw_only=True)
class Gap:
    code: str
    status: str
    missing: tuple[str, ...]
    why: str
    next_step: str
    materials: str
    kind: str = "internal"
    field: str = ""
    values: tuple[tuple[str, object], ...] = ()
    position: int | None = None
    item_id: int | None = None
    task_id: str = ""
    description: str = ""
    role: str = ""
    rule: str = ""
    source: SelectionSource | None = None
    review_number: int | None = None
    batch: int | None = None
    note: str = ""


def item_gaps(row: ReadinessRow, action: str | None) -> tuple[Gap, ...]:
    item = row.item
    if item.status == Status.EXCLUDED or row.state == "unverified":
        return ()
    task = item.source.source.item
    values = dict(row.values)
    role = "维护" if task.responsible == "maintenance" else "点检"
    context = dict(position=row.position, item_id=item.plan_item_id, task_id=task.task_id,
                   description=task.description_cn, role=task.responsible, rule=values.get("rule", ""),
                   source=item.source, review_number=item.origin.number if item.origin else None,
                   batch=row.last_number, values=row.values, note=item.note)
    if item.status == Status.PENDING:
        return (Gap(**context, code="judgment", status="待判断", missing=("status", "note"),
                    why=f"尚未确定本项{role}是否适用", next_step="复核适用性", materials="适用或排除决定及说明"),)

    gaps = []
    status = "已清空" if action == "clear" else "未填"
    if row.state == "reconfirm_required":
        status = "待重确认"
        gaps.append(Gap(**context, code="reconfirm", status=status, missing=("confirmation",),
                        why="原参数依据的适用判断已更新", next_step="按本次判断逐项重确认",
                        materials=f"本次判断依据及核对后的{role}参数"))
    for field in row.missing:
        label = LABELS[field]
        gaps.append(Gap(**context, code="missing", field=field, status=status, missing=(field,),
                        why=f"缺少{label}，无法确定本项{role}的执行条件", next_step=f"补录{label}", materials=label))
    for code in row.external:
        name, fields, why, materials = CHECKS[code]
        supplied = sum(field in values for field in fields)
        reference = status
        if status == "未填" and supplied:
            reference = "引用已填，待核" if supplied == len(fields) else "部分已填，待核"
        gaps.append(Gap(**context, kind="external", code=code, field=fields[0], missing=(name,),
                        status=reference,
                        why=f"本项{role}所需的{name}尚未核实，{why}", next_step=f"核实{name}", materials=materials))
    return tuple(gaps)
