# Task 19A 故障统计服务设计

**日期：** 2026-12-02

**状态：** 已批准，待实施

**范围：** Task 19 的可独立交付切片；不代表 Task 19 整体完成

## 1. 目标

新增一个内部、只读的故障统计查询服务，基于现有工单、故障分类和维修明细数据，统一产出：

- 指定时间窗口内的有效故障次数；
- 可计算的非计划停机总时长；
- 停机时长缺失的有效故障数量；
- 因发生时间不可归属而未进入任何统计窗口的有效故障数量；
- 支撑复核的明细行。

该服务为后续看板、导出和接口提供一致的领域口径，但本切片不创建这些交付物。

## 2. 非目标

本切片不包含：

- 页面、API、导出、权限或导航；
- 生产数据导入、MES 对接或生产日历；
- 历史纸质记录补录；
- 数据迁移或模型字段调整；
- Task 5 身份输入阻塞项的处理；
- Task 19 整体完成状态的关闭。

## 3. 方案选择

### 3.1 采用方案：独立服务层 + 不可变结果对象

在 `apps/workorders/services/metrics.py` 中实现查询和口径归一，返回不可变 dataclass。调用方不直接拼装 ORM 聚合，也不依赖页面或序列化格式。

选择该方案的原因：

- 统计口径集中，后续页面、API 和导出可复用；
- 可以直接用合成测试数据覆盖边界，无需等待真实生产数据；
- 不改变现有数据库结构，交付面小且可回滚；
- 明细与汇总来自同一计算路径，便于审计。

### 3.2 未采用方案

- **直接在页面或 API 中聚合：** 会提前耦合尚未设计的交付层，并造成口径重复。
- **数据库视图或迁移：** 当前字段足以表达口径，本切片没有新增持久化结构的必要。
- **只返回 ORM QuerySet：** 无法稳定表达缺失值状态、不可归属行和汇总结果。

## 4. 服务接口

```python
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID


class DowntimeDataStatus(StrEnum):
    COMPLETE = "complete"
    NOT_STOPPED = "not_stopped"
    MISSING = "missing"


@dataclass(frozen=True, slots=True)
class FailureEventMetric:
    work_order_id: UUID
    asset_id: UUID
    asset_code: str
    production_line: str
    work_order_status: str
    event_at: datetime | None
    downtime_duration: timedelta | None
    downtime_status: DowntimeDataStatus


@dataclass(frozen=True, slots=True)
class FailureMetricsReport:
    period_start: datetime
    period_end: datetime
    valid_failure_count: int
    total_unplanned_downtime: timedelta
    missing_downtime_count: int
    unattributed_failure_count: int
    events: tuple[FailureEventMetric, ...]
    unattributed_events: tuple[FailureEventMetric, ...]


def query_failure_metrics(
    *,
    period_start: datetime,
    period_end: datetime,
    asset_id: UUID | None = None,
    production_line: str | None = None,
) -> FailureMetricsReport:
    ...
```

结果对象不暴露可变集合。`valid_failure_count` 与 `events` 只包含落入查询窗口的有效故障；`unattributed_failure_count` 与 `unattributed_events` 则覆盖应用相同设备/产线筛选后、因时间规则无法归属到任何窗口的有效故障。

## 5. 统计口径

### 5.1 有效故障集合

服务只统计 `order_type=repair` 且 `event_classification=valid_failure` 的工单：

- 包含尚未关闭的有效故障；
- 排除已撤回工单；
- 重复报修、误报、计划维护、点检整改和其他非有效故障分类不进入统计；
- 不从历史纸质记录推断或补齐数据。

筛选条件：

- `asset_id` 为精确匹配；
- `production_line` 为精确匹配；
- 两个筛选条件可同时使用；
- 筛选同时作用于窗口内明细和不可归属明细。

### 5.2 发生时间归属

统计窗口采用半开区间 `[period_start, period_end)`。

时间归属规则：

1. `occurrence_status=known`：使用 `occurred_at`；若旧数据或外部导入绕过现有约束而缺少 `occurred_at`，则防御性地归入不可归属集合。
2. `occurrence_status=unknown`：使用 `discovered_at` 作为明确允许的回退时间。
3. `occurrence_status=unrecorded`：始终不可归属，即使存在发现、上报或创建时间也不回退。
4. 缺少 `RepairDetails` 的有效维修故障不可归属。
5. 不使用 `reported_at`、`created_at` 或其他时间作为隐式回退。

因此，刚好等于 `period_start` 的事件计入；刚好等于 `period_end` 的事件不计入。

### 5.3 停机时长

每条有效故障的停机数据分为三个显式状态：

- `complete`：生产影响为停机，且 `stopped_at`、`recovered_at` 均存在；时长为 `recovered_at - stopped_at`，计入总非计划停机时长。
- `not_stopped`：明确未停机；时长保持 `None`，不计入缺失数量，也不以零时长伪装成已测量数据。
- `missing`：缺少 `RepairDetails`、生产影响未记录，或旧数据绕过现有约束后形成停机时间不完整；时长为 `None`，计入 `missing_downtime_count`。

禁止以 `timedelta(0)` 填充缺失或未停机数据。这样调用方可以区分“明确没有停机”和“没有足够数据计算”。

### 5.4 汇总规则

- `valid_failure_count = len(events)`；
- `total_unplanned_downtime` 只累加 `complete` 行；没有可累加行时返回 `timedelta(0)`；
- `missing_downtime_count` 只统计窗口内 `missing` 行；
- `unattributed_failure_count = len(unattributed_events)`；
- 不可归属行不进入窗口内故障次数、停机总时长或缺失停机数量。

## 6. 参数校验与稳定性

- `period_start` 与 `period_end` 必须是时区感知的 datetime；
- 必须满足 `period_start < period_end`；
- 无效参数抛出 `ValueError`，并给出可定位的错误信息；
- 明细排序必须稳定：先按有效事件时间，再按工单主键；不可归属行按工单主键排序；
- 查询为只读，不更新工单或维修明细。

## 7. 测试策略

采用 TDD，并至少覆盖：

- 已知发生时间与未知发生时间回退；
- 未记录发生时间不回退到发现、上报或创建时间；
- 半开窗口起止边界；
- 未关闭有效故障纳入统计；
- 撤回、重复、误报、计划维护和整改排除；
- 设备与产线精确筛选及组合筛选；
- 缺少维修明细、完整停机时长与未记录生产影响；
- 明确未停机与缺失停机的区分；
- 时区不感知、空窗口或逆序窗口参数拒绝；
- 结果对象不可变且明细顺序稳定。

## 8. 文档与状态更新

实施完成后更新 `CONTEXT.md`、`STATUS.md`、设备维护 backlog 和单独的交接文档：

- 记录 Task 19A 已交付的范围和验证结果；
- 保持 Task 19 整体未完成；
- 保持 Task 5 为主要外部输入阻塞项；
- 下一步仍由 backlog 的未阻塞项或 Task 5 输入到达情况决定。

## 9. 完成标准

- 服务接口和口径按本文实现；
- 新增测试先红后绿，并覆盖上述关键边界；
- workorders 测试、全量测试、Django check、迁移漂移检查和 `./scripts/codex-check` 均通过；
- 无模型迁移、页面、API 或生产数据写入；
- 状态文档明确标记为 Task 19A 部分交付。
