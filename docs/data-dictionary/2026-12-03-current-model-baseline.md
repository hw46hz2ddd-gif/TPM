# 当前模型数据字典基线

**基线日期：** 2026-12-18

**基线分支：** `codex/task12-asset-plan-triggers`

**本次扩展起点：** `912657c`

**覆盖迁移：** `assets.0001`–`0004`、`workorders.0001`–`0004`、`maintenance.0001`–`0009`

## 1. 范围与阅读规则

本文只描述当前分支已经存在的设备台账、批准证据、导入记录、工单核心、检查目录、维护模板草稿及其送审和决定记录、逐设备勾选草稿及其修订历史、逐项适用性复核、维护豁免理由和触发参数草稿，不承诺未来迁移保持相同结构。事实冲突时依次以已应用迁移、当前模型、当前服务/测试、既有设计与交接文档为准。

字段表中的约定：

- `NULL` 表示数据库列是否允许空值；未注明时为否。
- `blank` 是 Django 表单/模型校验层是否允许空输入，不等同于数据库 `NULL`。
- “无显式默认”表示模型没有声明 `default`；它不代表业务上可省略。
- 表中的“默认 `None`”表示可空字段在新实例上的有效初始值，相关模型字段没有声明 `default=None`；迁移兼容判断仍以“无显式 `default`”为准。
- Django 会把主键以及 `auto_now` / `auto_now_add` 管理的时间字段视为系统管理字段，其中自动时间字段隐含 `blank=True`、`editable=False`；字段表不把这种隐含行为误写为用户可输入空值。
- `auto_now_add` 在创建时写入时间，`auto_now` 在通过模型保存时更新时间。
- `AssetApprovalImportRun.created_at` 例外地使用数据库 `Now()` 默认值，由插入数据库生成，而不是应用服务器时钟。
- `PROTECT` 阻止删除仍被引用的对象；`CASCADE` 随父对象删除关联记录。
- `state_version`、`details_version` 和 `classification_version` 是三个相互独立的乐观并发令牌，不能互换。
- 当前用户外键指向 `settings.AUTH_USER_MODEL`，只保存参与者引用，不表达生产身份来源、角色或授权范围。

## 2. 实体关系概览

| 源模型 | 关系 | 目标模型 | 删除行为 | 反向关系 | 当前语义 |
|---|---|---|---|---|---|
| `Asset` | 多对一、可空、自引用 | `Asset` | `PROTECT` | `children` | 父资产可空；模型校验拒绝直接或多级循环 |
| `AssetApprovalSnapshot` | 多对一、可空 | `AssetApprovalImportRun` | `PROTECT` | `approval_snapshots` | 旧快照可无运行记录；受控导入创建的每份快照必须归属同一提交运行 |
| `AssetApprovalSnapshot` | 一对一、共享主键 | `Asset` | `PROTECT` | `approval_snapshot` | 每台资产最多一份 Version 1 批准证据；应用 ORM 路径追加式保护 |
| `AssetImportIssue` | 多对一 | `AssetImportBatch` | `CASCADE` | `issues` | 批次删除时删除其问题明细 |
| `WorkOrder` | 多对一 | `Asset` | `PROTECT` | `work_orders` | 有工单的设备不能被删除 |
| `WorkOrder` | 多对一、可空 | 当前用户 | `PROTECT` | `accepted_work_orders` | 保存验收人；不代表角色授权 |
| `RepairDetails` | 一对一、共享主键 | `WorkOrder` | `CASCADE` | `repair_details` | 仅维修工单由服务创建详情记录 |
| `WorkOrderClassification` | 一对一、共享主键 | `WorkOrder` | `CASCADE` | `classification` | 维修/整改工单由服务创建报告与分类记录 |
| `WorkOrderClassification` | 多对一、可空 | 当前用户 | `PROTECT` | `reported_work_order_classifications` | 保存报告人引用 |
| `WorkOrderClassification` | 多对一、可空 | 当前用户 | `PROTECT` | `classified_work_order_classifications` | 保存分类人引用 |
| `WorkOrderClassification` | 多对一、可空 | `WorkOrder` | `PROTECT` | `duplicate_reports` | 重复报修指向主工单 |
| `WorkOrderStateEvent` | 多对一 | `WorkOrder` | `CASCADE` | `state_events` | 工单删除时删除状态事件 |
| `WorkOrderStateEvent` | 多对一、可空 | 当前用户 | `PROTECT` | `work_order_state_events` | 创建事件可无操作者，其他事件必须有操作者 |

当前服务把状态事件作为追加式历史写入；模型本身没有覆盖更新或删除方法来提供数据库级不可变性。

## 3. 字段数据字典

### 3.1 `Asset`

首次引入：`assets.0001_initial`

| 字段 | 类型 | NULL / blank / 默认 | 关系或自动行为 | 当前语义与约束 |
|---|---|---|---|---|
| `id` | UUID | 非空；默认 `uuid.uuid4` | 主键、不可编辑 | 稳定设备档案标识 |
| `asset_code` | `CharField(255)` | 非空；无显式默认 | 保存前去首尾空白 | 保留用户输入的显示大小写 |
| `asset_code_key` | `TextField` | 非空；无显式默认 | 唯一、不可编辑；保存时由 `asset_code.strip().casefold()` 生成 | 用于去首尾空白、Unicode 不区分大小写的唯一比较 |
| `name` | `CharField(255)` | 非空；无显式默认 | — | 设备名称 |
| `model` | `CharField(255)` | 非空；无显式默认 | — | 设备型号 |
| `location` | `CharField(255)` | 非空；无显式默认 | — | 设备位置 |
| `commissioning_year` | `PositiveIntegerField` | 非空；无显式默认 | `MinValueValidator(1)` | 投用年份，还受正数数据库约束保护 |
| `owner_name` | `CharField(255)` | 非空；无显式默认 | 无用户外键 | 当前仍是自由文本，不是已批准的责任人目录或账号映射 |
| `production_line` | `CharField(255)` | 非空；`blank=True`；无显式默认 | — | 可留空字符串的产线文本 |
| `process` | `CharField(255)` | 非空；`blank=True`；无显式默认 | — | 可留空字符串的工序文本 |
| `manufacturer` | `CharField(255)` | 非空；`blank=True`；无显式默认 | — | 可留空字符串的制造商文本 |
| `parent` | 自引用 `ForeignKey` | `NULL`；`blank=True`；默认 `None` | `PROTECT`，反向 `children` | 可选父资产；数据库拒绝自指，`full_clean()` 有界遍历拒绝多级循环 |
| `serial_number` | `CharField(255)` | 非空；`blank=True`；默认 `""` | 不唯一 | 允许空、重复和大小写变体，不推断设备身份 |
| `criticality` | `CharField(1)` | 非空；`blank=True`；默认 `""` | `Criticality` 枚举 | `""` 表示尚未记录；其余只允许 `A`、`B`、`C` |
| `commissioning_value` | `CharField(255)` | 非空；`blank=True`；默认 `""` | — | 保留审核来源中的完整投用值文本；不从 `commissioning_year` 回填 |
| `description` | `TextField` | 非空；`blank=True`；默认 `""` | — | 可选设备描述 |
| `model_mark` | `CharField(255)` | 非空；`blank=True`；默认 `""` | — | 来源中的型号标记，独立于必填 `model` |
| `created_at` | `DateTimeField` | 非空 | `auto_now_add` | 创建时间 |
| `updated_at` | `DateTimeField` | 非空 | `auto_now`；`save(update_fields=...)` 时强制加入 | 最近一次模型保存时间 |

默认排序：`asset_code_key` 升序。

### 3.2 `AssetApprovalImportRun`

首次引入：`assets.0004_controlled_asset_import`

| 字段组 | 类型 | NULL / blank / 默认 | 当前语义与约束 |
|---|---|---|---|
| `id` | UUID | 非空；默认 `uuid.uuid4` | 受控提交运行标识；创建后不可修改或删除 |
| `schema_version` / `approval_schema_version` | `PositiveSmallIntegerField` | 非空；默认 `1` | 当前数据库只允许运行与批准证据版本均为 `1` |
| `plan_digest` | `CharField(64)` | 非空；唯一 | 已确认规范计划的 SHA-256；相同计划只能提交一次 |
| `pristine_sha256` / `reviewed_sha256` | `CharField(64)` | 非空 | 固定工作簿对哈希；二者组合唯一，防止同一证据对重复提交 |
| `authorization_reference` / `backup_reference` / `software_revision` | `TextField` | 非空 | 执行授权、备份和软件版本引用；只保存引用，不保存凭据或文件内容 |
| `environment_id` / `database_name` | `TextField` | 非空 | 计划与执行环境绑定；运行时必须和显式配置、当前数据库一致 |
| 四个 before/after/count 字段组 | `PositiveIntegerField` | 非空 | 资产与快照提交前后数量及本次创建数；数据库约束要求数量守恒且创建数等于批准数 |
| `approval_count` / `duplicate_group_count` / `criticality_*_count` / `blank_*_count` | `PositiveIntegerField` | 非空 | 提交摘要；A/B/C 数量之和必须等于批准数 |
| `ordered_asset_id_digest` | `CharField(64)` | 非空 | 排序后规范资产 ID 列表的摘要，不暴露业务字段 |
| `created_at` | `DateTimeField` | 非空；不可编辑；数据库默认 `Now()` | 运行记录插入时的数据库时间，不是精确提交时间 |

实例保存强制首次插入；实例/QuerySet 更新、删除、批量创建、批量更新和 upsert 路径均被应用 ORM 守卫拒绝。该边界不抵御特权 SQL。

### 3.3 `AssetApprovalSnapshot`

首次引入：`assets.0003_asset_full_fidelity`

| 字段 | 类型 | NULL / blank / 默认 | 关系或自动行为 | 当前语义与约束 |
|---|---|---|---|---|
| `asset` | `OneToOneField` | 非空；无显式默认 | 主键；→ `Asset`，`PROTECT`，反向 `approval_snapshot` | 被批准资产；一台资产最多一份快照 |
| `import_run` | `ForeignKey` | `NULL`；`blank=True`；默认 `None` | → `AssetApprovalImportRun`，`PROTECT`，反向 `approval_snapshots` | 受控导入运行；可空仅兼容 0004 前已有快照 |
| `schema_version` | `PositiveSmallIntegerField` | 非空；默认 `1` | 数据库只允许 `1` | 证据载荷版本 |
| `pristine_sha256` | `CharField(64)` | 非空；无显式默认 | 模型校验 | 原始整改工作簿的 64 位小写十六进制 SHA-256 |
| `reviewed_sha256` | `CharField(64)` | 非空；无显式默认 | 模型校验 | 审核工作簿的 64 位小写十六进制 SHA-256 |
| `review_row_number` | `PositiveIntegerField` | 非空；无显式默认 | 数据库要求 `> 0` | 审核件中的批准行号 |
| `source_row_numbers` | `JSONField` | 非空；无显式默认 | 模型校验 | 非空、严格递增的正整数源行列表；布尔值不算整数 |
| `was_duplicate` | `BooleanField` | 非空；无显式默认 | — | 批准资产是否来自重复 Asset ID 组 |
| `approved_values` | `JSONField` | 非空；无显式默认 | 固定 Version 1 结构 | 15 列固定表头及保真类型标签值 |
| `review_note` | `TextField` | 非空；`blank=True`；默认 `""` | 模型校验 | 必须等于证据中经首尾空白规范化的审核备注 |
| `created_at` | `DateTimeField` | 非空 | `auto_now_add` | 快照创建时间 |

Version 1 固定列依次为 `批准_Asset ID`、`批准_父资产 ID`、`批准_设备名称`、`批准_型号`、`批准_制造商`、`批准_序列号`、`批准_投用日期`、`批准_关键度`、`批准_个人责任人`、`批准_位置`、`批准_描述`、`批准_型号标记`、`批准_生产线`、`批准_工序`、`审核备注`。每个值使用 `blank`、`string`、`integer`、`boolean`、`decimal`、`date` 或 `datetime` 标签；未知或非有限值被拒绝，十进制不得使用指数形式。批准 Asset ID 经 `strip().casefold()` 后必须匹配资产键。

实例更新/删除、QuerySet 更新/删除、`bulk_update`、`update_or_create` 和冲突忽略/更新批量写入均抛出 `ValidationError`。已有记录的 `get_or_create` 是只读安全路径；普通 `bulk_create` 仅为未来完整校验的导入服务保留。该边界是应用 ORM 级追加式保护，不抵御特权 SQL。

### 3.4 `AssetImportBatch`

首次引入：`assets.0002_asset_import_batch`

| 字段 | 类型 | NULL / blank / 默认 | 关系或自动行为 | 当前语义与约束 |
|---|---|---|---|---|
| `id` | UUID | 非空；默认 `uuid.uuid4` | 主键、不可编辑 | 导入批次标识 |
| `uploaded_filename` | `TextField` | 非空；无显式默认 | — | 上传时的文件名 |
| `status` | `CharField(10)` | 非空；无显式默认 | `Status` 枚举 | 批次处理状态 |
| `imported_count` | `PositiveIntegerField` | 非空；默认 `0` | — | 成功写入数量 |
| `issue_count` | `PositiveIntegerField` | 非空；默认 `0` | — | 检出问题数量 |
| `created_at` | `DateTimeField` | 非空 | `auto_now_add` | 批次创建时间 |

默认排序：`created_at` 降序。

### 3.5 `AssetImportIssue`

首次引入：`assets.0002_asset_import_batch`

| 字段 | 类型 | NULL / blank / 默认 | 关系或自动行为 | 当前语义与约束 |
|---|---|---|---|---|
| `id` | `BigAutoField` | 非空；数据库生成 | 隐式主键 | 问题记录标识 |
| `batch` | `ForeignKey` | 非空；无显式默认 | → `AssetImportBatch`，`CASCADE`，反向 `issues` | 所属导入批次 |
| `row_number` | `PositiveIntegerField` | `NULL`；`blank=True`；默认 `None` | — | 行级问题的源行号；文件级问题可为空 |
| `field_name` | `CharField(255)` | 非空；`blank=True`；无显式默认 | — | 涉及字段；非字段问题可为空字符串 |
| `original_value` | `TextField` | 非空；`blank=True`；无显式默认 | — | 原始值文本；不可用时为空字符串 |
| `reason` | `TextField` | 非空；无显式默认 | — | 问题原因 |

### 3.6 `WorkOrder`

首次引入：`workorders.0001_initial`；`state_version` 由 `workorders.0002_workorder_state_version` 增加。

| 字段 | 类型 | NULL / blank / 默认 | 关系或自动行为 | 当前语义与约束 |
|---|---|---|---|---|
| `id` | UUID | 非空；默认 `uuid.uuid4` | 主键、不可编辑 | 工单标识 |
| `asset` | `ForeignKey` | 非空；无显式默认 | → `Asset`，`PROTECT`，反向 `work_orders` | 工单所属设备 |
| `order_type` | `CharField(20)` | 非空；无显式默认 | `OrderType` 枚举 | 维护、维修或整改 |
| `status` | `CharField(24)` | 非空；默认 `pending` | `Status` 枚举 | 当前生命周期状态 |
| `state_version` | `PositiveBigIntegerField` | 非空；默认 `0` | 每次合法流转加1 | 工单状态的乐观并发令牌 |
| `execution_completed_at` | `DateTimeField` | `NULL`；`blank=True`；默认 `None` | 提交待验收时写入 | 维护执行完成时间，不是验收时间 |
| `accepted_by` | `ForeignKey` | `NULL`；`blank=True`；默认 `None` | → 当前用户，`PROTECT` | 关闭工单的验收人引用 |
| `accepted_at` | `DateTimeField` | `NULL`；`blank=True`；默认 `None` | 关闭时写入 | 工段长验收时间 |
| `created_at` | `DateTimeField` | 非空 | `auto_now_add` | 创建时间 |
| `updated_at` | `DateTimeField` | 非空 | `auto_now` | 最近一次模型保存时间 |

默认排序：`created_at` 降序，再按 `id` 升序。

### 3.7 `RepairDetails`

首次引入：`workorders.0003_repairdetails`

| 字段 | 类型 | NULL / blank / 默认 | 关系或自动行为 | 当前语义与约束 |
|---|---|---|---|---|
| `work_order` | `OneToOneField` | 非空；无显式默认 | → `WorkOrder`，`CASCADE`，主键，反向 `repair_details` | 维修工单详情；共享工单主键 |
| `details_version` | `PositiveBigIntegerField` | 非空；默认 `0` | 详情服务更新时增加 | 维修详情独立并发令牌 |
| `discovered_at` | `DateTimeField` | `NULL`；`blank=True`；默认 `None` | — | 故障发现时间；提交有效维修前由服务要求完整 |
| `occurrence_status` | `CharField(10)` | 非空；`blank=True`；默认 `""` | `OccurrenceStatus` 枚举 | 发生时间尚未记录、已知或明确未知 |
| `occurred_at` | `DateTimeField` | `NULL`；`blank=True`；默认 `None` | 与 `occurrence_status` 联动 | 已知时的实际发生时间 |
| `production_impact` | `CharField(12)` | 非空；`blank=True`；默认 `""` | `ProductionImpact` 枚举 | 是否停产的三态记录 |
| `stopped_at` | `DateTimeField` | `NULL`；`blank=True`；默认 `None` | 与停产状态联动 | 生产停止时间 |
| `recovered_at` | `DateTimeField` | `NULL`；`blank=True`；默认 `None` | 与停产状态联动 | 生产恢复时间 |
| `repair_actions` | `TextField` | 非空；`blank=True`；默认 `""` | — | 维修处置内容 |
| `treatment_result` | `TextField` | 非空；`blank=True`；默认 `""` | — | 处理结果 |
| `cause_status` | `CharField(16)` | 非空；`blank=True`；默认 `""` | `CauseStatus` 枚举 | 原因尚未记录、已查明或待分析 |
| `failure_cause` | `TextField` | 非空；`blank=True`；默认 `""` | 与原因状态联动 | 已查明时保存原因文本 |
| `equipment_status` | `CharField(12)` | 非空；`blank=True`；默认 `""` | `EquipmentStatus` 枚举 | 设备恢复状态 |
| `created_at` | `DateTimeField` | 非空 | `auto_now_add` | 详情创建时间 |
| `updated_at` | `DateTimeField` | 非空 | `auto_now` | 详情最近更新时间 |

### 3.8 `WorkOrderClassification`

首次引入：`workorders.0004_workorderclassification`

| 字段 | 类型 | NULL / blank / 默认 | 关系或自动行为 | 当前语义与约束 |
|---|---|---|---|---|
| `work_order` | `OneToOneField` | 非空；无显式默认 | → `WorkOrder`，`CASCADE`，主键，反向 `classification` | 维修/整改工单的报告与分类记录 |
| `classification_version` | `PositiveBigIntegerField` | 非空；默认 `0` | 分类服务更新时增加 | 分类记录独立并发令牌 |
| `report_source` | `CharField(20)` | 非空；`blank=True`；默认 `""` | `ReportSource` 枚举 | 报告来源尚未记录、设备报修或点检发现 |
| `reported_by` | `ForeignKey` | `NULL`；`blank=True`；默认 `None` | → 当前用户，`PROTECT` | 报告人引用，不表达授权 |
| `reported_at` | `DateTimeField` | `NULL`；`blank=True`；默认 `None` | — | 报告时间 |
| `observed_symptoms` | `TextField` | 非空；`blank=True`；默认 `""` | — | 报告人观察到的现象 |
| `event_classification` | `CharField(24)` | 非空；`blank=True`；默认 `""` | `EventClassification` 枚举 | 尚未分类、有效故障、点检整改或排除项 |
| `exclusion_reason` | `CharField(24)` | 非空；`blank=True`；默认 `""` | `ExclusionReason` 枚举 | 排除项的结构化原因；非排除项为不适用 |
| `exclusion_note` | `TextField` | 非空；`blank=True`；默认 `""` | 与排除原因联动 | 原因是 `other` 时必填 |
| `duplicate_primary` | `ForeignKey` | `NULL`；`blank=True`；默认 `None` | → `WorkOrder`，`PROTECT`，反向 `duplicate_reports` | 重复报修关联的主工单 |
| `classified_by` | `ForeignKey` | `NULL`；`blank=True`；默认 `None` | → 当前用户，`PROTECT` | 分类人引用，不表达授权 |
| `classified_at` | `DateTimeField` | `NULL`；`blank=True`；默认 `None` | — | 分类时间 |
| `created_at` | `DateTimeField` | 非空 | `auto_now_add` | 分类记录创建时间 |
| `updated_at` | `DateTimeField` | 非空 | `auto_now` | 分类记录最近更新时间 |

### 3.9 `WorkOrderStateEvent`

首次引入：`workorders.0001_initial`

| 字段 | 类型 | NULL / blank / 默认 | 关系或自动行为 | 当前语义与约束 |
|---|---|---|---|---|
| `id` | UUID | 非空；默认 `uuid.uuid4` | 主键、不可编辑 | 状态事件标识 |
| `work_order` | `ForeignKey` | 非空；无显式默认 | → `WorkOrder`，`CASCADE`，反向 `state_events` | 所属工单 |
| `from_status` | `CharField(24)` | 非空；`blank=True`；无显式默认 | 创建事件使用 `""` | 事件前状态 |
| `to_status` | `CharField(24)` | 非空；无显式默认 | 受合法边约束 | 事件后状态 |
| `actor` | `ForeignKey` | `NULL`；`blank=True`；默认 `None` | → 当前用户，`PROTECT` | 创建事件可空；其他事件必填 |
| `reason` | `TextField` | 非空；`blank=True`；无显式默认 | 保存前去首尾空白 | 退回和撤销原因 |
| `execution_completed_at` | `DateTimeField` | `NULL`；`blank=True`；默认 `None` | 流转时复制工单当前值 | 事件发生时的执行完成时间快照 |
| `occurred_at` | `DateTimeField` | 非空；无显式默认 | 服务默认使用当前时间 | 事件发生时间 |

默认排序：`occurred_at` 升序，再按 `id` 升序。

## 4. 枚举、空值和派生语义

### 4.1 存储枚举

| 模型/枚举 | 存储值 | 中文标签 | 空值语义 |
|---|---|---|---|
| `Asset.Criticality` | `""` (`unrecorded`) | 未记录 | 尚未记录审核关键度 |
|  | `A` | A | 已批准 A 级 |
|  | `B` | B | 已批准 B 级 |
|  | `C` | C | 已批准 C 级 |
| `AssetImportBatch.Status` | `pending` | 处理中 | 不允许空值 |
|  | `success` | 成功 | — |
|  | `failed` | 失败 | — |
| `WorkOrder.OrderType` | `maintenance` | 维护 | 不允许空值 |
|  | `repair` | 维修 | — |
|  | `rectification` | 整改 | — |
| `WorkOrder.Status` | `pending` | 待处理 | 不允许空值；默认值 |
|  | `in_progress` | 处理中 | — |
|  | `awaiting_acceptance` | 待验收 | — |
|  | `closed` | 已关闭 | 终态 |
|  | `withdrawn` | 已撤销 | 终态 |
| `RepairDetails.OccurrenceStatus` | `""` (`unrecorded`) | 尚未记录 | 尚未作出判断 |
|  | `known` | 已知 | `occurred_at` 必须非 `NULL` |
|  | `unknown` | 未知 | 已明确无法确定；`occurred_at` 必须为 `NULL` |
| `RepairDetails.ProductionImpact` | `""` (`unrecorded`) | 尚未记录 | 尚未判断是否停产 |
|  | `not_stopped` | 未停产 | 已明确未停产，停机/恢复时间必须为 `NULL` |
|  | `stopped` | 停产 | 停机和恢复时间都必须存在 |
| `RepairDetails.CauseStatus` | `""` (`unrecorded`) | 尚未记录 | 尚未判断原因 |
|  | `identified` | 已查明 | `failure_cause` 必须非空字符串 |
|  | `pending_analysis` | 未查明/待分析 | 已明确需要后续分析；原因文本保持空字符串 |
| `RepairDetails.EquipmentStatus` | `""` (`unrecorded`) | 尚未记录 | 尚未判断是否恢复 |
|  | `restored` | 已恢复 | — |
|  | `not_restored` | 未恢复 | — |
| `WorkOrderClassification.ReportSource` | `""` (`unrecorded`) | 尚未记录 | 尚未记录报告来源 |
|  | `manual_report` | 设备报修 | — |
|  | `inspection_finding` | 点检/检查发现 | — |
| `WorkOrderClassification.EventClassification` | `""` (`unrecorded`) | 尚未分类 | 尚未给出最终分类 |
|  | `valid_failure` | 有效故障 | 纳入有效故障口径 |
|  | `inspection_rectification` | 点检整改 | 与有效故障分开统计 |
|  | `excluded` | 排除项 | 必须给出结构化排除原因 |
| `WorkOrderClassification.ExclusionReason` | `""` | 不适用 | 非排除项的正常值，不表示缺失必填原因 |
|  | `duplicate` | 重复报修 | 必须关联 `duplicate_primary` |
|  | `no_fault_reproduced` | 未复现故障/设备正常 | — |
|  | `data_entry_error` | 录入错误 | — |
|  | `reporter_withdrew` | 报修人撤回 | — |
|  | `request_canceled` | 需求取消 | — |
|  | `other` | 其他 | 必须填写 `exclusion_note` |

数据库 `NULL` 只用于真正可缺省的时间和外键等字段；上述枚举的未记录状态使用空字符串而不是 `NULL`。`unknown` 和 `pending_analysis` 都是已作出的明确业务判断，不能与尚未记录互换。

### 4.2 派生属性

| 模型 | 属性 | 派生规则 |
|---|---|---|
| `RepairDetails` | `downtime_duration` | 仅 `production_impact=stopped` 且停机/恢复时间都存在时返回二者之差，否则返回 `None` |
| `RepairDetails` | `needs_cause_follow_up` | 工单已关闭且 `cause_status=pending_analysis` 时为真 |
| `WorkOrderClassification` | `is_valid_failure` | `event_classification=valid_failure` 时为真 |
| `WorkOrderClassification` | `is_inspection_rectification` | `event_classification=inspection_rectification` 时为真 |
| `WorkOrderClassification` | `is_excluded` | `event_classification=excluded` 时为真 |

这些属性都不是数据库字段，也不单独持久化。

## 5. 工单状态与事件定义

每个非创建流转都要求非空操作者和匹配的 `state_version`。维修或整改工单在提交、撤销或关闭时还要求匹配的 `classification_version`；维修工单在提交或关闭时另外要求匹配的 `details_version`。这些版本令牌分别保护工单状态、分类和维修详情，完整字段本身不能替代版本校验。

| 业务动作 | `from_status` | `to_status` | 事件原因 | 其他当前守卫 |
|---|---|---|---|---|
| 创建 | `""` | `pending` | 可空 | 操作者可空；维修工单同时建详情和分类，整改工单同时建分类 |
| 开始处理 | `pending` | `in_progress` | 可空 | 必须有操作者和匹配的 `state_version` |
| 撤销待处理 | `pending` | `withdrawn` | 必填 | 维修/整改还需匹配分类版本并通过排除分类守卫 |
| 提交验收 | `in_progress` | `awaiting_acceptance` | 可空 | 必填执行完成时间；维修需详情和分类完整并匹配各自版本，整改需分类完整 |
| 撤销处理中 | `in_progress` | `withdrawn` | 必填 | 维修/整改还需匹配分类版本并通过排除分类守卫 |
| 退回补充 | `awaiting_acceptance` | `in_progress` | 必填 | 必须有操作者和匹配的 `state_version` |
| 验收关闭 | `awaiting_acceptance` | `closed` | 可空 | 写入验收人/时间；维修需详情可关闭且分类有效，整改需分类有效 |

`closed` 与 `withdrawn` 没有出边，是当前终态。每次合法非创建流转把 `state_version` 加1，并在同一事务中追加 `WorkOrderStateEvent`；任一守卫或事件写入失败时事务回滚。

## 6. 数据库命名约束索引

### 6.1 `Asset`

| 约束名 | 效果 |
|---|---|
| `assets_commissioning_year_positive` | `commissioning_year > 0` |
| `assets_criticality_valid` | `criticality` 只允许空字符串、`A`、`B`、`C` |
| `assets_parent_not_self` | 父资产为空或不等于自身；多级循环由模型校验拒绝 |

### 6.2 `AssetApprovalImportRun`

| 约束名 | 效果 |
|---|---|
| `assets_import_run_hash_pair_unique` | pristine/reviewed 哈希对只能提交一次 |
| `assets_import_run_schema_v1` | 运行 schema version 为 `1` |
| `assets_import_run_approval_schema_v1` | 批准证据 schema version 为 `1` |
| `assets_import_run_references_nonblank` | 授权、备份、软件版本、环境和数据库引用均非空字符串 |
| `assets_import_run_asset_counts_match` | 资产后计数 = 前计数 + 创建数 |
| `assets_import_run_snapshot_counts_match` | 快照后计数 = 前计数 + 创建数 |
| `assets_import_run_created_counts_match` | 资产和快照创建数均等于批准数 |
| `assets_import_run_criticality_counts_match` | A/B/C 数量之和等于批准数 |

### 6.3 `AssetApprovalSnapshot`

| 约束名 | 效果 |
|---|---|
| `assets_approval_schema_v1` | `schema_version = 1` |
| `assets_approval_review_row_positive` | `review_row_number > 0` |

### 6.4 `WorkOrder`

| 约束名 | 效果 |
|---|---|
| `workorders_order_type_valid` | 类型只能是维护、维修或整改的存储值 |
| `workorders_status_valid` | 状态只能是5个当前存储值之一 |
| `workorders_execution_completion_required` | 待验收和已关闭状态必须有执行完成时间 |
| `workorders_acceptance_matches_closed` | 已关闭必须同时有验收人和验收时间；非关闭状态二者必须同时为空 |

### 6.5 `RepairDetails`

| 约束名 | 效果 |
|---|---|
| `workorders_repair_occurrence_status_valid` | 发生状态仅允许空字符串、`known`、`unknown` |
| `workorders_repair_occurrence_time_matches_status` | 仅 `known` 允许且要求发生时间；其他状态要求发生时间为空 |
| `workorders_repair_occurrence_not_after_discovery` | 两个时间都存在时，发生时间不得晚于发现时间 |
| `workorders_repair_production_impact_valid` | 生产影响仅允许空字符串、`not_stopped`、`stopped` |
| `workorders_repair_downtime_matches_impact` | 停产要求两项停机时间；未记录/未停产要求两项时间为空 |
| `workorders_repair_recovery_not_before_stop` | 两个时间都存在时，恢复不得早于停机 |
| `workorders_repair_cause_status_valid` | 原因状态仅允许空字符串、`identified`、`pending_analysis` |
| `workorders_repair_cause_matches_status` | 已查明要求原因文本；尚未记录/待分析要求原因文本为空 |
| `workorders_repair_equipment_status_valid` | 设备状态仅允许空字符串、`restored`、`not_restored` |

### 6.6 `WorkOrderClassification`

| 约束名 | 效果 |
|---|---|
| `workorders_classification_report_source_valid` | 报告来源只允许3个当前存储值 |
| `workorders_classification_event_type_valid` | 事件分类只允许4个当前存储值 |
| `workorders_classification_exclusion_reason_valid` | 排除原因只允许当前7个存储值 |
| `workorders_classification_fields_match_event_type` | 未分类、有效/整改和排除项分别要求匹配的分类人、时间及排除字段组合 |
| `workorders_classification_duplicate_matches_reason` | 只有 `duplicate` 要求且允许主工单关联 |
| `workorders_classification_note_matches_reason` | 只有 `other` 要求且允许非空说明 |
| `workorders_classification_not_self_duplicate` | 重复主工单不能引用当前工单自身 |

同设备、主工单报告完整、主工单未被排除和禁止重复链等规则由分类服务在事务中校验，不是上述数据库约束。

### 6.7 `WorkOrderStateEvent`

| 约束名 | 效果 |
|---|---|
| `workorders_event_transition_valid` | 只允许第5节列出的创建事件和6条流转边 |
| `workorders_event_reason_required` | 撤销或待验收退回处理中必须有非空原因 |
| `workorders_event_actor_required` | 除创建事件外必须有操作者 |

## 7. 迁移兼容记录

| 迁移 | 当前效果 | 数据兼容行为 |
|---|---|---|
| `assets.0001_initial` | 建立 `Asset`、编号唯一键和投用年份约束 | 初始迁移，无历史回填 |
| `assets.0002_asset_import_batch` | 建立 `AssetImportBatch` 和 `AssetImportIssue` | 新表，无历史回填 |
| `assets.0003_asset_full_fidelity` | 扩展 `Asset` 完整字段和父资产关系，建立 `AssetApprovalSnapshot` 及命名约束 | 纯结构迁移；已有资产的新字段保持空字符串/`NULL`，不从投用年份推断完整投用值，不创建任何批准快照或业务资产。迁移前必须排空并停止旧写入进程，迁移和新代码部署完成后才能恢复资产写入；新非空列不保留数据库默认值，旧模型不能继续插入资产 |
| `assets.0004_controlled_asset_import` | 建立追加式 `AssetApprovalImportRun`，并为批准快照增加受保护的可空运行引用 | 纯结构迁移；不创建或修改业务资产/快照，已有快照的 `import_run` 保持 `NULL` |
| `workorders.0001_initial` | 建立 `WorkOrder`、`WorkOrderStateEvent` 和基础约束 | 初始迁移，依赖资产导入迁移与可替换用户模型 |
| `workorders.0002_workorder_state_version` | 增加 `state_version` | 默认 `0` 兼容已有工单 |
| `workorders.0003_repairdetails` | 建立 `RepairDetails` 及9项约束 | `RunPython(backfill_repair_details, noop)` 使用 `bulk_create` 为当时所有 `order_type=repair` 工单建立默认详情；反向函数为 `noop`，不单独恢复回填前语义 |
| `workorders.0004_workorderclassification` | 建立 `WorkOrderClassification` 及7项约束 | `RunPython(backfill_work_order_classifications, noop)` 使用当前数据库别名，逐项 `get_or_create` 维修/整改分类行；反向函数为 `noop`，不单独恢复回填前语义 |
| `maintenance.0001_initial` | 建立 `CatalogVersion`、`CatalogItem` 和 5 项约束 | 依赖用户模型，仅建空表 |
| `maintenance.0002_catalog_reviews` | 建立 `CatalogReview`、`CatalogDecision` 和 6 项约束 | 依赖 0001 与用户模型，无数据回填 |
| `maintenance.0003_catalog_adjudication` | 增加送审历史边界、规则版本、裁定表和两项约束 | 原轮次两字段为空，无业务数据回填，回退会丢失新字段和裁定表 |
| `maintenance.0004_template_versions` | 新建维护模板、版本、项目和步骤四张表及九项约束 | 无数据回填。回退将删除四表及其内容 |
| `maintenance.0005_template_reviews` | 新建模板送审、决定两表，限制状态、待审数和生效数 | 不回填数据。回退会丢失模板审批历史，已保存版本保留 |
| `maintenance.0006_asset_plan_drafts` | 新建逐设备计划、修订、设备任务、勾选明细四张表及七项具名约束 | 不回填。回退会删除这四表及其历史，保留原设备和模板 |
| `maintenance.0007_asset_plan_applicability` | 新建复核记录、复核明细两张表和五项具名约束 | 无回填。回退删除两表及全部复核结果，原勾选稿保留 |
| `maintenance.0008_asset_maintenance_exemption` | 新建豁免理由记录和计数器 | 无回填。回退删除两表及其历史 |
| `maintenance.0009_asset_plan_triggers` | 新建触发配置批次、逐项变更和计数器 | 无回填。回退删除三表及其历史，既有复核和豁免保留 |

未来可以增加枚举值，但已有存储值的业务含义不得改变，不得通过新解释改变历史记录语义。未来拆分字段或重命名状态时必须提供显式数据迁移，并说明回滚或不可回滚边界。两次 `RunPython` 的反向函数均为 `noop`，不能把迁移框架的结构反向操作误写为业务数据回填可逆。

### 7.1 目录内容版本 · maintenance.0001

| 模型 | 字段 | 来源与约束 |
| --- | --- | --- |
| `CatalogVersion` | `id`、`sha256`、`parser_version` | UUID 主键。原始字节 SHA-256 与服务端解析版本联合唯一 |
| | `source_ref`、`created_by`、`created_at` | 首次登记的非空引用、受保护的账号外键、服务器创建时间。重试不覆盖 |
| `CatalogItem` | `id`、`version`、`task_id`、`task_key` | 自增主键。版本外键受保护，反向 `items`。原文本保留前导零和大小写，去首尾空白并 casefold 后版本内唯一 |
| | `description_cn`、`responsible`、`cadence` | 中文说明、行内责任 operator / maintenance、来源频次 daily / weekly / monthly / other |
| | `sheet_name`、`source_row_number` | 预检来源工作表和大于零的原行号 |

`register_catalog` 在一个事务中保存整本有效目录。发现同摘要和解析版本时，逐项比对并返回原记录。差异触发冲突，禁止缺行补写。公开 ORM 阻止改删和事后增补，特权 SQL 不在该保护范围。登记本身不代表正式批准。

### 7.2 目录送审及决定 · maintenance.0002

| 模型 | 字段 | 来源与约束 |
| --- | --- | --- |
| `CatalogReview` | `id`、`version`、`round_no` | 自增主键。受保护的版本外键，反向 `reviews`。版本内正整数轮号唯一，从 1 开始 |
| | `submitted_by`、`submitted_at`、`reference`、`status` | 送审账号、服务器送审时间、非空依据。每版最多一轮 pending，终态为 approved 或 rejected |
| `CatalogDecision` | `id`、`review`、`stage`、`passed` | 自增主键。受保护的送审外键，反向 `decisions`。每轮 engineering 和 business 各限一次。结论为布尔值 |
| | `actor`、`decided_at`、`reference`、`reason` | 决定账号、服务器决定时间、非空证据和理由。两个模型的账号外键都受保护 |

自 0003 起，写入前在 PostgreSQL 中先获取本厂目录的事务级咨询锁，再锁目录版本并校验轮号。工程通过后才能记录业务决定，任一驳回终结本轮。普通驳回后补证重送另起一轮，两方都要重新记录。确认编号冲突后须改表并登记新版本。沿决定、送审、版本追溯摘要和解析规则。账号关联用于记录历史，正式权限和证据真实性验证待独立实施。

### 7.3 工程裁定 · maintenance.0003

| 模型 | 字段 | 来源与约束 |
| --- | --- | --- |
| `CatalogReview` | `identity_rule`、`baseline` | 新轮规则 1，基准为当时最近通过的业务决定，外键受保护。首版无基准。旧轮两字段为空，已批准证据按原规则读取，旧待审只能驳回后重送 |
| `CatalogAdjudication` | `id`、`review`、`case_key` | 自增主键、受保护轮次外键、服务重算的 SHA-256。按轮次和标识唯一，约束 `catalog_unique_finding` |
| | `kind`、`outcome` | `catalog_valid_finding` 允许 same_id 对应 same_task 或 reused，renumber 对应 independent 或 renumbered，manual 只允许 reused 或 renumbered |
| | `sources`、`pairs` | JSON 对象含 before 和 after 两侧有序条目主键，另存人工指出的旧新行主键对数组。仅用于证据，不建立任务关联。服务按冻结历史校验来源，数据库不为 JSON 内的编号建立外键 |
| | `actor`、`decided_at`、`reason`、`reference` | 受保护的已保存账号、服务器带时区时间、非空理由与证据引用。公开接口禁止改删 |

[编号裁定服务](../../apps/maintenance/catalog_adjudication.py)在工程决定前接受裁定。确认冲突与本轮驳回原子提交。换文件后由工程师核实更正。审批历史按成功业务决定的递增主键确定先后。启用前须停用旧写入服务，避免旧进程绕过串行化与编号校验。该机制不能代替正式身份授权、证据验真或对特权写入的控制。

### 7.4 维护模板草稿 · maintenance.0004

所有外键均为 `PROTECT`，文本必填且由服务清除首尾空白。版号、位置及计数使用 `PositiveIntegerField`，各有大于零的检查约束。模板外的三张表使用自增主键。

| 模型 | 字段 | 约束及用途 |
| --- | --- | --- |
| `MaintenanceTemplate` | `id` | 系统分配的 UUID 主键。名称随版本保存，同名模板相互独立 |
| `TemplateVersion` | `template`、`number` | 模板外键与递增版号联合唯一。保存新稿时锁模板并核对期望版号 |
| | `catalog`、`review` | 引用固定的 CatalogVersion 和 CatalogReview。服务核对同一目录、同一轮双通过及编号裁定 |
| | `name`、`scope`、`source_ref`、`source_version`、`reason` | 名称、推荐适用范围、依据文件及版本、变更原因，均为 TextField |
| | `created_by`、`created_at`、`item_count` | 用户外键、自动记录的带时区创建时间、项目总数 |
| `TemplateItem` | `version`、`position`、`catalog_item` | 引用 TemplateVersion 和 CatalogItem。每版位置唯一，每版目录行唯一。任务编号、说明、责任、频次和表行来自该行 |
| | `acceptance`、`step_count` | 项目级验收要求文本和步骤总数 |
| `TemplateStep` | `item`、`position` | 引用 TemplateItem，同一项目内位置唯一 |
| | `action`、`standard`、`pass_criteria`、`result_requirement` | 四个 TextField 分别描述操作、检查标准、合格判定和需要记录的结果 |

[内部服务](../../apps/maintenance/template_versions.py)仅追加完整草稿。每次新建都会产生独立模板，编辑时须明确提供全部内容。读取时按已存计数核对项目和步骤自 1 开始连续，并[复核目录来源](../../apps/maintenance/template_drafts.py)。数据库约束不能代替跨表来源校验。公开 ORM 禁止改写，特权写入另行治理。这里不存实际执行结果或批准决定。回退 0004 将删除全部模板草稿和明细。

### 7.5 模板送审与决定 · maintenance.0005

[模板审批服务](../../apps/maintenance/template_reviews.py)只在内部记录指定保存版本的模拟审批。两表均用自增主键，所有外键均为 `PROTECT`。送审及决定各自有独立的账号、时间和非空依据，编写人仍取自 TemplateVersion。三个动作允许由同一账号分别完成。

| 模型 | 字段 | 约束及用途 |
| --- | --- | --- |
| `TemplateReview` | `template`、`version` | 模板外键和目标 TemplateVersion 一对一引用。每版最多一次送审，服务核对归属 |
| | `baseline` | 可空的 TemplateVersion 外键。保存送审时该模板的生效版。首次批准前为空 |
| | `submitted_by`、`submitted_at`、`reference` | 送审账号、服务器自动记录的带时区时间、送审依据文本 |
| | `status` | `template_review_valid_status` 限制为 pending、effective、rejected、superseded。条件唯一约束 `template_one_pending` 和 `template_one_effective` 各按模板限制一条 |
| `TemplateDecision` | `review`、`passed` | 送审记录一对一引用，布尔值表示通过或驳回。旧批准被替代后原决定保留 |
| | `actor`、`decided_at`、`reason`、`reference` | 决定账号、服务器自动记录的带时区时间、理由与依据文本。决定只追加 |

版本没有送审记录时为草稿。仅最新草稿可编辑、送审。待审暂停编辑，驳回或生效后要显式复制为下一版才可修改。原内容、原决定均保留。批准先锁模板再核对基准及来源，在同一事务内切换状态并记录决定。驳回不影响当前生效版本。

若同一模板的待审基准误指向自身，或送审依据损坏，禁止批准。驳回时仍核对模板归属及未决定状态，要求完整的驳回理由和依据。驳回记录保留原异常，另起新稿须重新核验内容。跨模板关系异常时禁止批准或驳回。

读取已批准版本的审批状态、读取或复制生效版、送审和批准新稿时，服务按版号核对该模板截至目标版的批准记录。首次批准的基准须为空，之后每次批准的基准须指向紧邻的上一次批准，跳过未送审和已驳回的版本。若基准缺失或错指，返回 `template_inconsistent`。仍可查阅断点之前的审批记录和已驳回记录。

若旧进程在待审期间另存了更新的草稿，仍只允许对明确指定的原待审版记录驳回。驳回不会批准、提交或覆盖后来的草稿。送审、决定、复制在锁定模板后再核实并锁定操作账号。账号已删除时返回 `invalid_actor`，不写入历史。账号存在性检查不授予业务权限。

`read_template` 默认查最新保存稿，`effective_template` 只查当前生效版，无生效版返回 `None`。模板或指定版本不存在会报错。用 `template_status` 追溯指定版的送审和决定。状态与关联一致性由服务校验，特权 SQL 不受普通 ORM 防护。回退 0005 会删除所有模板送审、状态和决定，保留 0004 的已保存内容，须提前备份。实际部署还需停用不检查送审状态的旧写入进程。

### 7.6 逐设备勾选草稿与修订历史 · maintenance.0006

四表均以 `BigAutoField` 为主键，字段均不可空，关联采用 `PROTECT`。公开 ORM 拒绝增删改。只有[保存服务](../../apps/maintenance/asset_plan_drafts.py)可以在核验后通过内部写入口追加完整草稿。此保护不能阻止特权 SQL。

| 模型 | 字段 | 约束及用途 |
| --- | --- | --- |
| `AssetPlan` | `asset` | 与 Asset 一对一，反向为 `maintenance_plan`。同一设备的维护和点检共用一条历史 |
| `AssetPlanVersion` | `plan`、`number` | 计划外键，反向为 `versions`。正整数修订号在计划内唯一，约束为 `plan_positive_revision`、`plan_unique_revision` |
| | `catalog`、`review` | 分别引用 CatalogVersion 和该目录通过的 CatalogReview 轮次 |
| | `created_by`、`created_at`、`reason` | 保存账号、自动写入的带时区时间、去除首尾空白后的非空变更原因文本 |
| | `item_count` | 完整清单的明细数，由 `plan_has_selections` 限制为正整数 |
| `AssetTask` | `asset`、`task_key` | 设备外键和规范化 Task ID 文本联合唯一，约束为 `plan_asset_task_identity`。同设备移除后再选同号任务时复用身份 |
| `PlanItem` | `version`、`task`、`template_item` | 分别引用修订、设备任务及固定版本的 TemplateItem。修订的反向为 `items`，`plan_unique_task` 限制同一稿内任务唯一 |
| | `position` | 正整数显示顺序，稿内唯一，约束为 `plan_positive_position`、`plan_unique_position` |

首存预期号为 0，此后须匹配最大修订号。服务按设备、计划、模板 UUID 升序、账号的顺序加锁，复核最新稿和新勾选。仅保存有勾选的模板及其所选行。失败不追加，未选项不表示豁免，最新稿没有生效或派单效力。

[读取服务](../../apps/maintenance/asset_plan_history.py)按原版核验来源、批准链、设备归属、任务键、数量和连续顺序。目标修订及此前的修订号须从 1 连续递增。所选版本的批准时间不得晚于保存时间，直接替代它的批准时间不得早于保存时间。时间精度相同时允许相等。正常换版保留原标准，另报当前生效版号。最新稿损坏时可查摘要，修复前禁止续编。回退 0006 会丢失全部草稿和设备任务身份，已有业务数据时须单独评估和备份。

### 7.7 逐项适用性与排除理由 · maintenance.0007

两表均使用 `BigAutoField` 主键和 `PROTECT` 关联，只有 `origin` 允许 NULL。公开 ORM 禁止增删改，内部[复核服务](../../apps/maintenance/asset_plan_applicability.py)在同一事务中追加整次记录和完整快照。特权 SQL 仍需单独治理。

| 模型 | 字段 | 约束及用途 |
| --- | --- | --- |
| `ApplicabilityReview` | `version`、`number` | 关联 AssetPlanVersion，反向为 `applicability_reviews`。稿内复核序号从 1 递增。具名约束 `applicability_review_number`、`applicability_positive_number` 限制唯一及正数 |
| | `actor`、`created_at`、`reason` | 指向保存账号。自动写入带时区的保存时间。每次统一填写一条非空变更原因，清空备注时也要填写 |
| | `item_count` | 该稿全部明细数量，约束 `applicability_has_items` 限制为正整数 |
| `ApplicabilityItem` | `review`、`plan_item` | 关联复核和原 PlanItem，反向复核明细名为 `items`。约束 `applicability_unique_item` 限制同次同项唯一 |
| | `status`、`note` | `applicability_valid_status` 限制为 pending、applicable、excluded。待确认的备注可空，适用依据和不适用理由由服务逐行校验为非空文本 |
| | `is_explicit` | 布尔值，独立记录本次是否明确提交该行。即使结论与说明未变，重申也记为真 |
| | `origin` | 可空的 ApplicabilityReview 外键。未明确提交的初始待确认项为空，明确判断指向本次，沿用时指向同稿中实际作出该判断的原记录 |

保存时按设备、计划、模板 UUID、账号顺序取锁，核对勾选稿号和复核序号。模板已替代时须先重选或移除。仅勾选行可复核。新稿默认为待确认，紧邻上稿的结论和说明只供对照。复核不改变勾选稿号，也不批准、豁免或派单。

[历史核验](../../apps/maintenance/applicability_history.py)按目标复核序号核对每行最近一次明确提交的记录及实际沿用的判断，损坏和缺号在摘要中标明。按表头和本稿完整明细双向核对归属，归属冲突的摘要只显示序号及问题。早期无关行损坏不阻止独立完整的后续复核。若保存时间早于勾选稿或实际沿用的判断，整次保存回滚。回退 0007 会丢失复核历史，已有业务数据须单独评估并备份。

### 7.8 维护豁免理由 · maintenance.0008

[维护豁免服务](../../apps/maintenance/asset_maintenance_exemption.py)通过 `ExemptionCounter(version, number)` 和 `ExemptionRecord` 记录每稿独立的最新号与历史。记录固定设备 UUID、稿号、配置时所用的复核及复核号、前条、动作、操作者、时间、理由、依据与变更原因。仅点检且无复核时复核号为零。撤回清空当次理由和引用。此处只保存豁免草稿。

### 7.9 维护项周期与触发配置草稿 · maintenance.0009

[内部服务](../../apps/maintenance/asset_plan_triggers.py)仅向最新有效稿中已判适用的维护项追加参数。三表以 BigAutoField 为主键，关联使用 PROTECT，公开 ORM 禁止增删改。

| 模型 | 字段 | 约束与用途 |
| --- | --- | --- |
| `TriggerCounter` | `version, number` | 与 AssetPlanVersion 一对一。无记录时预期号为 0，首次写入后必须为正 |
| `TriggerBatch` | `version, asset_uuid, draft_number, number, review, review_number` | 固定设备、稿和当时复核。稿内配置号唯一，三个版本号均为正数 |
| | `actor, change_reason, created_at, item_count` | 记录启用账号、统一变更原因、服务端时间、正数变更行数 |
| `TriggerEntry` | `batch, plan_item, judgment, origin, previous` | 每批同一勾选行唯一。judgment 独立关联当批逐项复核明细，核对勾选行与复核归属。origin 固定该行最近明确判断的复核。previous 仅在该行首次记录时为空 |
| | `action, parameters` | save、reconfirm 或 clear。JSON 存该行保留的全部已知参数，清空写空对象。精确数值用十进制文本，时间保留偏移和可用的时区名 |

[规则检查](../../apps/maintenance/trigger_rules.py)按分支列出待补参数和外部待核事项。[历史读取](../../apps/maintenance/trigger_history.py)核对计数器、归属、行数及前条关系。结构冲突破坏整稿续写条件，单项历史依据损坏只影响依赖它的项目。计数器和历史同时遭特权改写仍需独立审计。回退前须评估并备份已有记录。

### 7.11 设备计划模拟送审 · maintenance.0011

同一设备计划跨勾选稿连续计轮。首次送审前以下三表均无该设备记录，升级时不补造送审或决定。全部外键使用 PROTECT，公共 ORM 禁止写入。

| 模型 | 持久内容和约束 |
| --- | --- |
| `PlanReviewCounter` | 每计划独立保存设备 UUID 和最新正轮号，用于发现末轮丢失 |
| `PlanReviewRound` | 关联计划与原稿，固定设备 UUID、稿号、轮号、提交人及时间。每计划轮号唯一，最多一轮 pending。payload 保存格式版本 1 的完整 JSON 快照，digest 保存内容校验值。仅允许将 pending 终结为 returned 或 checked |
| `PlanReviewDecision` | 每轮至多一个决定，固定设备 UUID、轮号、操作账号和时间。returned 必须说明理由，checked 可附说明。两者均释放编辑锁，均不授予执行资格 |

回退将丢失送审历史和待审锁。先核实待审记录并备份。内容校验不能代替生产审计和独立备份。

## 8. 当前未实现边界

以下能力未实现，不在当前模型基线中，也不能从现有字段推断：

- 真实责任人目录、人员身份和账号映射；`owner_name` 仍是自由文本。
- 风险因子、评分规则版本、阈值、审批和变更历史。
- 正式模板审批授权及证据验真、逐设备计划的正式授权、豁免生效、计划批准、生效、实际触发和执行记录。
- MES 设备映射、运行小时/次数读数和时效状态。
- 操作点检记录、检查项实例及点检来源外键。
- 通知、提醒、接收人和送达记录。
- 除批准证据快照外，设备、评分、计划、责任人和其他关键字段的通用变更审计。
- 未查明原因的原因分析后续事项及其10工作日目标。
- 工单/统计页面、API、导出以及生产权限边界；设备列表/编辑、导入结果和异常 CSV 等既有资产功能不属于此未实现项。

本次已交付受控转换/导入实现，但 70 条真实审核资产仍未导入。真实只读计划生成需要一次明确授权；任何写入还需要另一份明确批准，且必须点名可执行计划摘要、工件认证标签、目标环境、授权与备份引用。这份基线不表示 Task 5、Task 7 整体、Task 8、Task 18 整体或 Task 19 整体已经完成。后续任何模型设计或真实数据执行都必须作为新的、明确批准的独立切片处理。
