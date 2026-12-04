# 维修工单详情与验收守卫设计

日期：2026-12-02

## 意图

在现有 `apps.workorders` 通用工单状态机上，为故障维修工单增加结构化维修记录，使维护人员能够完整记录故障时间、生产停机、维修处置、处理结果、故障原因和设备恢复状态，并在提交待验收及工段长关闭时由同一事务化服务强制校验。

本切片服务于维护人员和工段长：维护人员在处理中形成可验收的维修记录；工段长只能关闭已恢复且记录完整的设备维修工单。故障原因尚未查明时允许明确标记“未查明/待分析”，但不得用空白冒充已填写原因。

## 目标

- 维修专属数据与通用 `WorkOrder` 状态模型分离。
- 明确区分故障发生时间未知与尚未填写。
- 明确区分是否导致生产停止与尚未填写。
- 对停机、恢复时间和发生/发现时间实施数据库可表达的静态约束。
- 提交待验收前要求维修处置、处理结果、原因状态和设备恢复状态等记录完整。
- 关闭维修工单前额外要求设备已经恢复。
- 允许原因状态为“未查明/待分析”的已恢复维修工单关闭，并明确暴露其后续原因分析需求。
- 防止并发编辑覆盖维修详情，或用调用者未看过的详情版本提交/关闭工单。
- 保持维护和整改工单的现有状态行为不变。

## 非目标

- 不实现原因分析后续事项的负责人、设备工程师复核、工段长关闭、10 个工作日目标或每周提醒。
- 不实现角色授权、真实人员目录、页面、API、表单或通知。
- 不实现 MES、附件、重复报修合并、误报分类、活动工单唯一约束或统计看板。
- 不改变现有五个工单状态及允许边。
- 不为维护或整改工单增加本切片的维修详情。

## 反目标

- 不把“未查明/待分析”保存为自由文本魔法值。
- 不用 JSON 字段绕过数据库约束和后续统计需求。
- 不允许非维修工单通过空维修字段污染通用模型。
- 不创建缺少责任人、日历和生命周期的半成品原因分析事项。
- 不允许直接模型写入成为受支持的业务入口；创建、详情更新和状态流转继续通过服务完成。

## 既有约束

- Python 3.12、Django 5.2 LTS、PostgreSQL 16，SQLite 用于快速测试。
- `apps.workorders.services.transitions` 是状态流转的唯一业务写入口。
- 状态流转使用 `transaction.atomic()`、`select_for_update()` 和必填 `expected_state_version`。
- 维修工单仍使用通用状态：待处理、处理中、待验收、已关闭、已撤销。
- 执行完成时间与工段长验收时间保持分离。
- 生产 PostgreSQL 版本、身份目录和厂内日历仍待 IT/业务输入，本切片不得依赖它们。

## 考虑过的方案

### 方案 1：把维修字段直接加入 `WorkOrder`

优点是查询和跨字段数据库约束直接，迁移数量少。缺点是维护、维修、整改共用模型会出现大量只对一种类型有效的空字段；后续维护清单和整改记录继续扩展时，通用核心会迅速膨胀。

### 方案 2：一对一 `RepairDetails`（采用）

`WorkOrder` 继续负责通用身份和状态；`RepairDetails` 只负责维修记录及其内部一致性。跨表的“仅维修工单可有详情”和“提交/关闭必须有完整详情”由锁定后的服务层校验，单表内部时间和枚举组合由数据库约束保护。

这需要一个详情服务和一次额外关联读取，但边界清晰，后续统计可使用普通字段和索引，也不会把维修概念泄漏到其他工单类型。

### 方案 3：JSON 维修记录

优点是字段扩展快；缺点是条件约束、查询统计、迁移和审计都更弱。故障统计和停机时长是明确后续用途，因此不采用。

## 模块边界

```text
apps.workorders.models
  WorkOrder
  WorkOrderStateEvent
  RepairDetails

apps.workorders.services.repairs
  update_repair_details(...)
  InvalidRepairDetails

apps.workorders.services.transitions
  create_work_order(...)
  transition_work_order(...)
  InvalidWorkOrderTransition
```

- 创建维修工单时，`create_work_order` 在同一事务中创建空白 `RepairDetails`。
- `update_repair_details` 是维修详情的唯一业务更新入口，只允许处理中的维修工单。
- `transition_work_order` 在维修工单提交待验收和关闭时调用维修详情守卫。
- 原因分析后续事项将在独立切片中读取已关闭维修详情的原因状态，不在本切片创建。

## 数据模型

### RepairDetails

`RepairDetails` 与 `WorkOrder` 一对一关联，随工单删除而级联；工单本身仍没有正常删除流程。

字段：

- `work_order`：一对一主键，关联 `WorkOrder`。
- `details_version`：非负整数，默认 0；每次成功详情更新加 1。
- `discovered_at`：可空；提交待验收前必填。
- `occurrence_status`：`""`（尚未记录）、`known`（已知）、`unknown`（未知）。
- `occurred_at`：可空；`known` 时必填，其他状态必须为空。
- `production_impact`：`""`（尚未记录）、`not_stopped`（未停产）、`stopped`（停产）。
- `stopped_at`、`recovered_at`：可空；停产时必须同时存在且恢复时间不得早于停机时间，其他状态必须同时为空。
- `repair_actions`：维修处置文本；更新时去除首尾空白，提交待验收前必须非空。
- `treatment_result`：处理结果文本；更新时去除首尾空白，提交待验收前必须非空。
- `cause_status`：`""`（尚未记录）、`identified`（已查明）、`pending_analysis`（未查明/待分析）。
- `failure_cause`：故障原因文本；更新时去除首尾空白。`identified` 时必须非空，其他状态必须为空。
- `equipment_status`：`""`（尚未记录）、`restored`（已恢复）、`not_restored`（未恢复）。
- `created_at`、`updated_at`：系统时间戳。

数据库约束：

- `occurrence_status`、`production_impact`、`cause_status`、`equipment_status` 只能使用固定值。
- `known` 必须有 `occurred_at`；`unknown` 或尚未记录时 `occurred_at` 必须为空。
- `occurred_at` 与 `discovered_at` 都存在时，发生时间不得晚于发现时间。
- `stopped` 必须同时有停机和恢复时间，且恢复不得早于停机；`not_stopped` 或尚未记录时两个时间必须为空。
- `identified` 必须有非空 `failure_cause`；`pending_analysis` 或尚未记录时 `failure_cause` 必须为空。服务层额外拒绝纯空白文本。

派生属性：

- `downtime_duration`：停产且两个时间存在时返回恢复时间减停机时间，否则返回 `None`。
- `needs_cause_follow_up`：工单已关闭且 `cause_status == pending_analysis` 时为真。它只表达后续需求，不创建事项。

### 迁移与既有数据

- 新迁移创建 `RepairDetails` 和命名约束。
- 数据迁移为数据库中已经存在的 `order_type=repair` 工单创建空白详情，避免升级后出现无法通过服务补录的历史维修工单。
- 新建维修工单由创建服务同步创建详情；维护和整改工单不创建详情。
- 数据库无法用单表检查约束表达“一对一目标必须是维修类型”；服务层是该跨表规则的权威业务入口。

## 详情更新服务

```python
update_repair_details(
    *,
    work_order_id: UUID,
    expected_state_version: int,
    expected_details_version: int,
    discovered_at: datetime | None,
    occurrence_status: str,
    occurred_at: datetime | None,
    production_impact: str,
    stopped_at: datetime | None,
    recovered_at: datetime | None,
    repair_actions: str,
    treatment_result: str,
    cause_status: str,
    failure_cause: str,
    equipment_status: str,
) -> RepairDetails
```

行为：

1. 在同一事务中对 `WorkOrder` 和 `RepairDetails` 加行锁。
2. 要求工单类型为维修、状态为处理中、`state_version` 与调用者读取值一致、`details_version` 与调用者读取值一致。
3. 去除三个文本字段的首尾空白，校验枚举和所有时间/条件组合。
4. 保存全部详情字段并把 `details_version` 加 1。
5. 返回更新后的详情。

任何版本过期、非维修类型、非处理中状态或字段组合非法时抛出 `InvalidRepairDetails`，且不写入任何字段。不存在的工单继续保留 `WorkOrder.DoesNotExist`；缺失详情表示数据完整性错误，不静默创建。

详情更新不增加 `WorkOrder.state_version`。详情只能在处理中编辑；提交待验收会增加 `state_version`，退回后再次编辑和提交也会形成新的状态版本。独立的 `details_version` 防止两个处理中编辑互相覆盖。

## 提交与关闭守卫

`transition_work_order` 增加可选参数：

```python
expected_repair_details_version: int | None = None
```

### 维修工单提交待验收

除现有操作者、状态版本和执行完成时间校验外，还必须：

- 提供 `expected_repair_details_version`，并与锁定后的详情一致。
- `discovered_at` 已填写。
- `occurrence_status` 为 `known` 或 `unknown`，且时间组合有效。
- `production_impact` 为 `not_stopped` 或 `stopped`，且停机时间组合有效。
- `repair_actions` 和 `treatment_result` 去除空白后非空。
- `cause_status` 为 `identified` 或 `pending_analysis`；已查明时有非空原因文本。
- `equipment_status` 为 `restored` 或 `not_restored`。

缺少任何项目时抛出 `InvalidWorkOrderTransition`，工单状态、版本、详情和事件数均保持不变。

### 维修工单关闭

除现有待验收到关闭校验外，还必须：

- 提供并匹配 `expected_repair_details_version`，确保工段长验收的是所见详情版本。
- 详情仍满足提交完整性。
- `equipment_status == restored`。

`cause_status == pending_analysis` 不阻止关闭。关闭后 `needs_cause_follow_up` 为真，后续切片据此创建原因分析事项。设备未恢复时关闭失败，工段长只能退回处理中继续维修或补充记录。

### 其他流转

- 非维修工单不要求维修详情版本，现有行为保持不变。
- 维修工单开始处理、退回处理中或撤销时不要求详情完整；撤销仍使用现有必填原因。
- 待验收状态不能编辑维修详情；必须先退回处理中。

## 事务与并发

- 详情更新锁定工单和详情，先校验两个版本再写入。
- 维修提交/关闭在现有工单行锁事务内锁定并读取详情。
- 状态更新、版本增加和状态事件仍在同一事务内；任一步骤失败则全部回滚。
- 详情版本过期与状态版本过期都使用领域异常提示调用者刷新，而不是覆盖较新的数据。
- 同一服务内固定锁顺序为先 `WorkOrder`、后 `RepairDetails`，避免详情更新与状态流转形成锁顺序反转。

## 测试与验收

- 创建维修工单同步创建空白详情；维护和整改工单不创建。
- 数据迁移可为既有维修工单补建详情。
- 每组枚举、发生/发现时间、停机/恢复时间和原因组合在数据库约束及服务层得到验证。
- 详情文本被去除首尾空白；纯空白处置、结果或已查明原因不能提交。
- 非维修、非处理中、过期状态版本和过期详情版本更新均失败且无部分写入。
- 完整维修记录可以提交待验收；每个缺失字段分别阻止提交且不产生事件。
- 未恢复设备可以形成完整记录并提交，但不能关闭；退回后可继续编辑。
- 已恢复且原因已查明的维修工单可以关闭。
- 已恢复且原因待分析的维修工单可以关闭，关闭后 `needs_cause_follow_up` 为真。
- 详情写入或状态事件写入失败时，相关事务完全回滚。
- 维护和整改工单的现有创建、流转和拒绝矩阵保持通过。
- Django 全量测试、系统检查、迁移漂移检查、`git diff --check`、`./scripts/codex-check` 和一次性 PostgreSQL 16 全量套件全部通过。

## 留给实施者的决定

- 异常英文文案的具体措辞；测试固定异常类型和关键行为，不固定完整句子。
- 测试工厂函数、枚举内部类和私有守卫函数的命名与拆分。
- 在不改变公开服务签名和事务边界的前提下，查询复用及 `select_related` 的小幅优化。
- 数据库约束名称应使用 `workorders_` 前缀并保持 PostgreSQL 兼容，具体后缀由实施计划固定。

