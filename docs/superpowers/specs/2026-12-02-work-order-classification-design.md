# 工单故障分类与排除元数据设计

日期：2026-12-02

> 状态：用户已于 2026-12-02 批准方案 A 及本文设计；实现已按 TDD 完成，并通过 SQLite 与 PostgreSQL 16.15 各 160 项全量测试。

## 意图

在现有通用工单状态机和维修详情之上增加独立的报修事实与最终事件分类，使操作人员提交的来源、报告者、现象和报告时间能够与维护人员给出的业务分类分开保存，并让重复、误报和撤销类记录使用结构化原因退出有效故障统计。

本切片服务于操作人员、维护人员和工段长之间的分类交接：报告事实不预判事件性质；维护人员在待处理或处理中给出最终分类；提交待验收、撤销和工段长关闭都通过同一事务化状态服务复核当前分类版本及必填组合。

## 目标

- 为维修和整改工单创建一对一 `WorkOrderClassification`，不把分类字段塞入通用 `WorkOrder` 或维修专属 `RepairDetails`。
- 记录来源、报告者、现象和报告时间，并与故障发生、发现、停机及恢复时间保持分离。
- 最终分类明确区分有效故障、点检整改和排除项；无停产的有效故障仍保持有效故障分类。
- 有效故障只能落在具备 `RepairDetails` 的维修工单；整改工单不得绕过故障发现、发生和停机字段被标为有效故障。
- 维修工单可以在未停产时由维护人员判定为有效故障或点检整改；已停产的维修不能判定为点检整改。
- 排除项只使用已批准原因：重复报修、未复现故障/设备正常、录入错误、报修人撤回、需求取消、其他。
- 重复报修必须关联同设备、已完成非排除分类的主工单；不允许自关联、链式重复或跨设备关联。
- “其他”排除原因必须填写去除首尾空白后仍非空的说明；其他原因不得保存“其他”说明。
- 分类更新、提交待验收、撤销及关闭使用独立分类版本，拒绝调用者未看过的分类内容。
- 维修和整改工单提交待验收前必须拥有完整且非排除的分类；排除项必须通过撤销终止，不进入验收关闭路径。
- 关闭前再次校验分类完整性和版本，使工段长验收的是提交后冻结的同一份分类。
- 保持计划维护工单及现有维修详情行为不变。

## 非目标

- 不实现角色授权、厂内身份映射、登录、页面、API、表单或通知。
- 不实现点检记录、异常源记录或页面的真实外键；本切片只保存来源类型，待任务 16/17 接入具体来源对象。
- 不实现报表、风险评分、MES、原因分析后续事项、正式工厂日历、附件或活动工单去重。
- 不改变五个通用工单状态及已批准状态边。
- 不把“工段长复核排除项”新增为一个状态；排除项沿用已批准的撤销终态，后续通知/权限切片负责让工段长可见并限制角色。
- 不允许在待验收、已关闭或已撤销状态编辑报修事实或分类。

## 反目标

- 不用自由文本表示最终分类或排除原因。
- 不根据是否停产自动推断有效故障或点检整改。
- 不因 `order_type` 为维修或整改而自动推断最终事件分类；工单类型只限制不可能的组合，实际分类仍由维护人员明确提交。
- 不允许重复项关联另一个排除项，避免形成重复链或无法解释的统计归属。
- 不允许直接模型写入成为受支持的业务入口。

## 既有约束

- Python 3.12、Django 5.2 LTS、PostgreSQL 16；快速测试使用 `config.test_settings` 的 SQLite。
- `apps.workorders.services.transitions` 是创建和状态流转的唯一业务写入口。
- 状态流转使用 `transaction.atomic()`、`select_for_update()` 和必填 `expected_state_version`。
- 维修详情继续由 `RepairDetails`、`update_repair_details` 和独立 `details_version` 管理。
- 锁顺序保持 `WorkOrder` → `RepairDetails`（适用时）→ `WorkOrderClassification`，避免不同写服务产生锁顺序反转。
- 产品行为使用 TDD；先看到目标测试因能力缺失而失败，再写最小实现。

## 考虑过的方案

### 方案 A：独立一对一 `WorkOrderClassification`（采用）

通用 `WorkOrder` 继续负责状态，`RepairDetails` 继续负责维修记录，新的分类记录负责报告事实、最终分类和排除关系。它拥有独立版本，后续统计可以直接查询结构化字段，点检模块也可在不污染维修详情的情况下补接来源对象。

代价是状态服务在提交、撤销和关闭时多锁定一行，并新增一个更新服务；换来边界清晰、并发语义明确，以及对维修和整改工单一致的分类方式。

### 方案 B：扩展 `RepairDetails`

文件和表数量较少，但会把操作人员报告事实、维护人员分类和维修执行记录混在一起；整改工单目前没有 `RepairDetails`，因此还会迫使整改工单创建不适用的维修字段。不采用。

### 方案 C：把字段直接加入 `WorkOrder`

查询最直接，但维护工单会携带大量不适用字段，通用核心也会继续吸收点检、计划和维修专属概念。不采用。

用户已选择方案 A。

## 模块边界

```text
apps.workorders.models
  WorkOrder
  RepairDetails
  WorkOrderClassification
  WorkOrderStateEvent

apps.workorders.services.classifications
  update_work_order_classification(...)
  InvalidWorkOrderClassification

apps.workorders.services.repairs
  update_repair_details(...)  # 保持分类/停产组合一致

apps.workorders.services.transitions
  create_work_order(...)
  transition_work_order(...)
  InvalidWorkOrderTransition
```

- 新建维修或整改工单时，`create_work_order` 在同一事务中创建空白分类记录；维护工单不创建。
- `update_work_order_classification` 是报告事实和最终分类的唯一业务更新入口，只允许待处理或处理中的维修/整改工单。
- `update_repair_details` 在把维修记录改为停产时读取并锁定分类记录；若当前分类为点检整改则拒绝，防止先分类、后改详情绕过组合约束。
- `transition_work_order` 在维修/整改工单提交待验收、撤销和关闭时锁定并校验分类记录与版本。
- 角色权限在服务调用前编排；本切片只记录传入的报告者和分类操作者。

## 数据模型

### WorkOrderClassification

`WorkOrderClassification` 与 `WorkOrder` 一对一关联，随工单删除而级联；工单本身仍没有正常删除流程。

字段：

- `work_order`：一对一主键，关联维修或整改工单。
- `classification_version`：非负整数，默认 0；每次成功更新加 1。
- `report_source`：`""`（尚未记录）、`manual_report`（设备报修）、`inspection_finding`（点检/检查发现）。
- `reported_by`：可空，关联 `settings.AUTH_USER_MODEL` 并使用 `PROTECT`；提交、撤销或关闭前必填。
- `reported_at`：可空的带时区时间；提交、撤销或关闭前必填。
- `observed_symptoms`：去除首尾空白后保存；提交、撤销或关闭前必须非空。
- `event_classification`：`""`（尚未分类）、`valid_failure`（有效故障）、`inspection_rectification`（点检整改）、`excluded`（排除项）。
- `exclusion_reason`：`""`，或 `duplicate`、`no_fault_reproduced`、`data_entry_error`、`reporter_withdrew`、`request_canceled`、`other`。
- `exclusion_note`：去除首尾空白后保存；仅 `other` 时必填，其他情况必须为空。
- `duplicate_primary`：可空，关联 `WorkOrder` 并使用 `PROTECT`；仅 `duplicate` 时必填。
- `classified_by`：可空，关联 `settings.AUTH_USER_MODEL` 并使用 `PROTECT`；最终分类非空时必填。
- `classified_at`：可空的带时区时间；由服务在成功分类时写入，与 `classified_by` 成对出现。
- `created_at`、`updated_at`：系统时间戳。

数据库可表达的约束：

- 来源、最终分类和排除原因只能使用固定值。
- 未分类时，排除原因、说明、重复主工单、分类人和分类时间全部为空。
- 有效故障或点检整改时，排除原因、说明和重复主工单全部为空，分类人和分类时间非空。
- 排除项必须有排除原因、分类人和分类时间。
- `duplicate` 必须有 `duplicate_primary`，其他原因不得有该关联。
- `other` 必须有非空 `exclusion_note`，其他原因不得有该说明。服务层额外拒绝纯空白文本。
- `duplicate_primary` 不得指向当前工单自身。

跨行/跨表规则由服务层校验：

- 分类记录只属于维修或整改工单。
- `valid_failure` 只允许用于维修工单，保证现有 `RepairDetails` 的发现、发生、停机及恢复守卫适用。
- `inspection_rectification` 可用于维修或整改工单；维修详情已明确 `production_impact=stopped` 时不得选择该分类。
- 重复主工单必须与当前工单属于同一设备。
- 重复主工单必须是维修或整改工单，且其分类已完成为有效故障或点检整改，不能是排除项。
- 已被其他重复项引用的主工单必须持续保持报告事实完整且最终分类为有效故障或点检整改；不得清空分类、清空报告事实或改为排除项。有效故障与点检整改之间仍可在可编辑状态内更正。

### 派生语义

- `is_valid_failure`：最终分类为 `valid_failure`；不检查 `production_impact`，因此未停产事件仍可为真。
- `is_inspection_rectification`：最终分类为 `inspection_rectification`。
- `is_excluded`：最终分类为 `excluded`。
- 后续统计以这些结构化分类为准，不以 `order_type`、停产状态或终态自行推断。

## 更新服务

```python
update_work_order_classification(
    *,
    work_order_id: UUID,
    expected_state_version: int,
    expected_classification_version: int,
    report_source: str,
    reported_by: AbstractBaseUser | None,
    reported_at: datetime | None,
    observed_symptoms: str,
    event_classification: str,
    exclusion_reason: str,
    exclusion_note: str,
    duplicate_primary_id: UUID | None,
    actor: AbstractBaseUser | None,
    classified_at: datetime | None = None,
) -> WorkOrderClassification
```

行为：

1. 在同一事务中确定当前工单和可选重复主工单的 UUID，按 UUID 顺序一次性锁定所有参与的 `WorkOrder`；当前工单为维修类型时随后锁定其 `RepairDetails`，最后按 UUID 顺序锁定对应 `WorkOrderClassification`。
2. 要求工单类型为维修或整改，状态为待处理或处理中，状态版本与分类版本均匹配。
3. 去除现象和排除说明首尾空白，校验来源、时间、最终分类、排除原因和关联组合。
4. 校验工单类型、最终分类与现有维修详情的组合：整改工单不能标为有效故障；已记录停产的维修不能标为点检整改。
5. 当最终分类非空时要求 `actor`，将其保存为 `classified_by`，并使用传入的带时区 `classified_at` 或当前时间；未分类时两者保持为空。
6. 对重复主工单校验同设备、非自身、报告事实完整且最终分类为有效故障或点检整改。
7. 若当前工单已有重复项引用，拒绝清空任何必填报告事实、清空最终分类或改为排除项。
8. 保存全部字段并把 `classification_version` 加 1。

字段可以在待处理或处理中被完整覆盖，支持维护人员修正报告事实或分类；进入待验收、关闭或撤销后冻结。角色切片将限制谁可以改报告事实、谁可以提交最终分类；本切片只保证状态和数据一致性。

`update_repair_details` 延续同一锁顺序，在锁定工单和维修详情后锁定当前分类记录；若拟保存的 `production_impact=stopped` 且当前最终分类为 `inspection_rectification`，抛出 `InvalidRepairDetails` 并回滚。这样无论先修改分类还是先修改维修详情，都不能形成停产点检整改组合。

任何类型、状态、版本、时间、枚举或组合非法时抛出 `InvalidWorkOrderClassification`，不产生部分写入。不存在的工单保留 `WorkOrder.DoesNotExist`；缺失分类记录视为数据完整性错误，不静默创建。

## 状态流转守卫

`transition_work_order` 增加可选参数：

```python
expected_classification_version: int | None = None
```

对维修或整改工单的以下流转，必须提供并匹配锁定后的分类版本：

### 提交待验收

- 报告来源、报告者、报告时间和现象完整。
- 最终分类为有效故障或点检整改；排除项不能提交待验收。
- 维修工单仍须同时通过现有维修详情完整性和详情版本校验。
- 事件分类不由停产状态自动决定；`production_impact=not_stopped` 的维修详情可以与 `valid_failure` 共存。
- 整改工单只能以点检整改分类提交；维修工单以点检整改分类提交时，完整维修详情的 `production_impact` 必须为 `not_stopped`。

### 撤销

- 报告事实完整。
- 最终分类必须为排除项，并满足原因、说明或重复主工单组合。
- 现有状态事件 `reason` 仍作为本次撤销操作说明并保持必填；结构化 `exclusion_reason` 用于统计口径，两者职责不同。
- 待处理和处理中的维修/整改工单均可在先完成排除分类后撤销。

### 关闭

- 分类版本必须与工段长读取版本一致。
- 分类仍完整且为有效故障或点检整改。
- 维修工单仍须同时通过设备已恢复等维修关闭守卫。
- 分类在待验收状态不可编辑，因此关闭时的再次校验同时证明工段长复核的是提交时同一份分类。

其他流转：

- 维修/整改工单从待处理开始处理、从待验收退回处理中时不要求分类完整；退回后可继续编辑并产生新分类版本。
- 维护工单不创建分类记录，也不要求分类版本，现有行为不变。

## 迁移与既有数据

- 新迁移创建 `WorkOrderClassification`、命名约束和重复主工单索引。
- 数据迁移为数据库中已有的维修及整改工单补建空白分类记录；不为维护工单创建。
- 空白历史记录明确表示“尚未补录”，不推断来源、报告者或最终分类。
- 新建维修/整改工单由创建服务同步创建空白分类记录；迁移和服务都使用可重复的 `get_or_create` 语义避免重复。
- 已关闭或已撤销的历史空白记录保留为不完整历史数据；不回写猜测值，也不重开终态。后续报表必须把未补录历史标为缺失，而不是算作有效故障或零故障。

## 事务与并发

- 分类更新先按 UUID 排序锁定全部参与的工单行，再锁当前维修详情（适用时），最后按相同 UUID 顺序锁定分类记录；不得先锁当前分类再锁重复主工单，避免两个并发关联形成锁顺序反转。
- 维修详情更新使用 `WorkOrder` → `RepairDetails` → `WorkOrderClassification`，与分类和状态服务保持相同的单工单锁序。
- 提交、撤销和关闭沿用工单行锁，再锁维修详情（适用时），最后锁分类记录。
- 分类更新不增加 `WorkOrder.state_version`；状态流转会增加状态版本，分类自身每次更新增加 `classification_version`。
- 状态版本和分类版本任一过期都拒绝写入；维修流转还继续要求详情版本。
- 状态更新、验收字段和状态事件写入仍在同一事务中；任何分类或维修守卫失败时全部回滚。

## 测试与验收

- 创建维修和整改工单同步创建空白分类记录；维护工单不创建。
- 数据迁移为既有维修/整改工单补建分类记录，并保持维护工单无记录。
- 来源、报告时间、现象、最终分类、排除原因、分类人/时间及版本组合在服务和数据库约束中得到验证。
- 纯空白现象或“其他”说明被拒绝；无时区报告/分类时间被拒绝。
- 非维修/整改、终态、待验收、过期状态版本或过期分类版本更新失败且无部分写入。
- 有效故障与点检整改不能携带排除字段；每个排除原因都可保存，只有 `other` 需要说明。
- 整改工单不能保存有效故障分类；停产维修不能保存或提交点检整改分类；未停产维修可以明确选择有效故障或点检整改。
- 已分类为点检整改的维修工单不能通过后续维修详情更新改为停产；失败时详情字段和两个版本均保持不变。
- 重复项拒绝缺少主工单、自关联、跨设备主工单、未分类主工单、排除主工单和重复链；合法主工单被 `PROTECT`，且在仍被引用时不能改为排除项。
- 完整有效故障和点检整改可提交待验收；无停产的完整维修工单仍可按有效故障提交。
- 缺少报告事实、未分类或排除项不能提交待验收，且不产生状态事件。
- 排除项可从待处理或处理中撤销；非排除分类、缺失结构化原因或缺失撤销操作说明不能撤销。
- 关闭时分类版本过期、分类缺失或分类被排除均失败；有效故障/点检整改与现有维修关闭守卫共同通过后可关闭。
- 退回处理中后可以修正分类；旧分类版本的再次提交或关闭命令被拒绝。
- 维护工单和既有维修详情、状态事件回归测试保持通过。
- Django 全量测试、系统检查、迁移漂移检查、`git diff --check`、`./scripts/codex-check` 和一次性 PostgreSQL 16 全量套件全部通过。

## 留给实施者的决定

- 异常英文文案的具体措辞；测试固定异常类型和关键行为，不固定完整句子。
- 私有标准化/校验函数和测试辅助函数的命名与拆分。
- 分类记录的默认排序；业务查询尚未接入，不为此增加无用途索引。
- 在不改变公开服务签名、锁顺序和事务边界的前提下进行小幅查询复用。
