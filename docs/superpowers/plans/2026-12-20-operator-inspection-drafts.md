# Task 12 第十三阶段操作点检配置草稿与整稿检查 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 设备工程师可分批保存适用点检的周期草稿、核实历史，在最新设备稿中同时定位点检和维护缺口。

**Architecture:** 在同一勾选稿和适用性复核下，点检单独记录计数器、批次和明细。共用规范化与证据核验逻辑，按职责限制规则和写入口。整稿读取核对同一版本，分别汇总两侧结果。

**Tech Stack:** Python 3.12、Django 5.2 LTS、PostgreSQL 16、内存 SQLite，沿用现有依赖。

**Spec:** [已批准设计 I01–I15](../specs/2026-12-20-operator-inspection-drafts-design.md)，批准内容见本地 `9c39f8a`，基线 `main@2f4f826`。用户于 2026-12-20 确认本计划及当前会话逐项实施方式。七项开发已在本地完成。

## Global Constraints

- 仅操作已勾选、已判适用的 `Operator`。日、周、月保留来源频次。Other 显式选择 `calendar`、`shift`、`condition`、`manufacturer`。点检拒绝 `runtime`、`dual`，维护原规则不变。
- 只写最新稿。按稿共享总复核号，维护、点检各自编号。上稿只供对照。批量原子写，禁止继承、越权改判或改变维护豁免。
- 整稿始终只读。按“无法核实 → 须重选 → 仍需补录 → 本阶段资料已齐”取首个命中。外部待核单列。无稿为 `draft_required`。
- 只用合成数据和隔离测试库。无真实导入、审批、锁稿、执行、到期推算、派单、页面、对外 API、日历或 MES 调用。无生产身份或依赖改动。
- 只在 `codex/task12-phase-thirteen` 逐项 TDD。每项用本项列出的路径独立提交，保留其他工作区。未另获授权不推送或创建 PR。

## Review Focus

- F1 夏令时回拨的两个同名本地时刻须区分，跳过的时刻须拒绝（任务 1）。
- F2 计数器消失但批次仍在时，禁止当成初次填写（任务 3）。
- F3 前次点检已清空，重新判适用时不能复活旧参数或要求重确认（任务 4）。
- F4 紧邻上稿未选本项，更早一稿有同号任务，也不能取其内容填补对照（任务 5）。
- F5 外层事务读到表面正常却点检号过时的中间报告，须丢弃并重读（任务 7）。

---

## 文件与运行约定

路径相对 `apps/maintenance/`，命令在项目根执行。规则在 `inspection_rules.py`，证据与历史在 `inspection_history.py`，冻结结果在 `inspection_results.py`，内部入口在 `asset_plan_inspections.py`。表追加到 `models.py`。整稿仍用 `asset_plan_readiness.py`、`readiness_results.py`、`readiness_consistency.py`。任务中的代码是独立测试的名称及核心断言，准备数据和调用见各步骤。

```sh
export PY="${PY:-./.venv/bin/python}" DEBUG=true PYTHONDONTWRITEBYTECODE=1
export MT=apps.maintenance.tests
run_inspection_tests() { "$PY" manage.py test --settings=config.test_settings "$@"; }
git status --short --branch
./scripts/codex-check
run_inspection_tests
```

本工作树可先设 `PY=/Users/louiswang/Maintenance/TPM/.venv/bin/python`。合并基线 SQLite 发现 804 项，740 通过、64 跳过。PostgreSQL 803 通过、1 跳过。若基线变动，先定位差异。每步先确认失败来自预期断言或缺失接口，排除环境问题。各项末步在项目根为本项已改文件构造 `files` 数组，应用文件加 `apps/maintenance/` 前缀，根目录文档用原路径。`message` 使用末步指定的提交说明。

```sh
git add -- "${files[@]}" && git diff --cached --check && git commit -m "$message" -- "${files[@]}"
```

### Task 1: 点检规则与操作校验（I03–I07、F1）

**Files** 新建 `inspection_rules.py`、`tests/test_inspection_rules.py`。

**Interfaces** 复用 `trigger_rules` 的 `TriggerChange`、`Assessment`、`assess`、`validate_change`、`encode` 和 `decode`。导出 `assess_inspection(cadence: ChecklistCadence, values: dict) -> Assessment` 和 `validate_inspection(cadence: ChecklistCadence, change: TriggerChange, previous: dict, *, needs_confirmation: bool) -> Assessment`。

- [x] 1. 用 `SimpleTestCase` 和 `test_trigger_rules.TIME`。固定三种频次各测默认、改频和只交默认值。Other 遍历九种日历频次、每班、状态及三种厂家下层规则。每班用 `TIME` 加 `rule="shift", shift="A"`。厂家先只选规则。另测空白、未知键、递归、残留字段、删除不匹配、普通无变化和非法动作。用 `America/New_York` 的 2026-11-01 01:30 两种 fold 和 03-08 02:30 测时间往返。

```python
def test_other_empty(self): self.assertEqual(result.missing, ("rule",))
def test_shift(self): self.assertEqual((result.missing, result.external), (("shift_basis",), ("calendar", "schedule", "overnight")))
def test_condition(self): self.assertEqual((result.missing, result.external), ((), ("signal",)))
def test_manufacturer(self): self.assertEqual(result.missing, ("model", "document", "revision", "page", "underlying"))
def test_forbid_dual(self): self.assertRaises(ValidationError, assess_inspection, ChecklistCadence.DAILY, {"rule": "dual"})
def test_fold(self): self.assertNotEqual(encode(early), encode(late))
def test_gap(self): self.assertRaises(ValidationError, assess_inspection, ChecklistCadence.DAILY, gap)
```

- [x] 2. 运行 `run_inspection_tests "$MT.test_inspection_rules"`，预期缺点检规则模块。
- [x] 3. 实现两个接口。按设计 §2 只允许四种规则，写入和解码后同检。调用既有校验处理字段与删改动作，值错误保留 `invalid_trigger` 和字段路径。禁止固定频次通过 `dual` 绕过限制。
- [x] 4. 运行 `run_inspection_tests "$MT.test_inspection_rules" "$MT.test_trigger_rules"`，两套均通过。
- [x] 5. 按本项文件提交 `Validate operator inspection rules without changing maintenance triggers`。

### Task 2: 可追溯点检记录与空表迁移（I15）

**Files** 修改 `models.py`，新建 `migrations/0010_operator_inspections.py`、`tests/test_inspection_storage.py`。

**Interfaces** 新增 `InspectionCounter`、`InspectionBatch`、`InspectionEntry`，沿用 `_History` 和同名后缀的 Trigger 模型字段、类型及 `_writer` 内部写入口。反向关系用 `inspection_counter`、`inspection_batches`、`entries`。

- [x] 1. 仿 `test_trigger_storage.StorageTests` 用 `self.operator` 造已复核点检。分别验证同稿同号批次、重复批内行、重复计数器、非正编号和条数、非法动作、普通增改删与删除所引账号。迁移测试使用 `MigrationExecutor` 从 `0009_asset_plan_triggers` 升至 0010，保留旧维护记录并注册清理恢复叶节点。

```python
def test_counter_per_draft(self): self.assertRaises(IntegrityError, InspectionCounter._writer.bulk_create, [duplicate])
def test_protected_actor(self): self.assertRaises(ProtectedError, self.peer.delete)
def test_append_only(self): self.assertRaises(ValidationError, entry.save)
def test_new_tables(self): self.assertEqual(added, {"maintenance_inspectioncounter", "maintenance_inspectionbatch", "maintenance_inspectionentry"})
def test_upgrade(self): self.assertEqual((existing_after, new_counts), (existing_before, (0, 0, 0)))
```

- [x] 2. 运行 `run_inspection_tests "$MT.test_inspection_storage"`，预期找不到点检模型。
- [x] 3. 按设计 §4.2 定义三个模型，所有证据外键使用 `PROTECT`。使用独立约束名，检查 `save/reconfirm/clear`、正数和三组唯一键。
- [x] 4. 运行 `"$PY" manage.py makemigrations maintenance --name operator_inspections --settings=config.test_settings`，核对只新增三张空表及其约束，无数据回填或旧表变更。
- [x] 5. 运行 `run_inspection_tests "$MT.test_inspection_storage" "$MT.test_trigger_storage"`，要求约束和前后迁移均通过。
- [x] 6. 按本项文件提交 `Protect inspection batches, entries and per-draft counters`。

### Task 3: 核实当前点检与整条证据链（I01、I02、I12、F2）

**Files** 新建 `inspection_history.py`、`inspection_results.py`、`asset_plan_inspections.py`、`tests/inspection_fixtures.py`、`tests/test_inspection_history.py`。修改 `trigger_history.py` 提取共用核验。

**Interfaces** `inspection_history.capture(version: AssetPlanVersion) -> tuple[ApplicabilityReview | None, int, list[int]]`，依次为复核、头号、批次主键。定义别名 `Captured`。提供 `verify(asset: AssetRef, version: AssetPlanVersion, captured: Captured, draft: PlanDraft | None, rows: list[PlanItem]) -> TriggerHistory` 和 `inspection_history(asset_id: UUID, *, draft_number: int | None = None) -> TriggerHistory`。入口模块提供 `_current(asset: AssetRef, version: AssetPlanVersion, captured: Captured) -> InspectionResult`，冻结结果含 `asset: AssetRef`、`draft: PlanDraft | None`、`review_number: int`、`number: int | None`、`items: tuple[TriggerRow, ...]`、`blockers: tuple[str, ...]`、`previous: PreviousDraft | None`。沿用 `trigger_results` 行与历史值对象。

- [x] 1. 定义 `InspectionFixture(TriggerFixture)`，沿用第 1 稿的维护 `self.m`、日点检 `self.o`。另设 `add_other(self) -> None` 用 `self.catalog_a.items.get(task_id="O-1")` 按 `TriggerFixture.expanded` 方式发布额外点检，保存第 2 稿并重取 `self.m, self.o, self.other_o`。用内部写入口构造两批合法值及独立损坏样本。覆盖无点检、全排除、未判断、空值、缺尾、错挂外稿、跨职责、错误前条、假判断、混入运行量。改坏第 1 批参数，分别保留可信第 2 批和损坏共同来源判断。后者在第 2 批后先独立重申适用，再损坏两批共同依赖的旧判断，避免直接破坏本稿最新复核。

```python
def test_only_operator_rows(self): self.assertEqual(tuple(x.item.plan_item_id for x in view.items), (self.o,))
def test_counter_missing(self): self.assertEqual((view.number, view.blockers), (None, ("history_inconsistent",)))
def test_lost_tail(self): self.assertEqual(history.missing_ranges, ((2, 2),))
def test_foreign_claim(self): self.assertNotIn("外来理由", repr(history))
def test_later_full_save(self): self.assertEqual((row.state, history.batches[0].changes[0].before), ("filled", ()))
def test_same_broken_origin(self): self.assertEqual((row.state, row.values), ("unverified", ()))
```

- [x] 2. 运行 `run_inspection_tests "$MT.test_inspection_history"`，预期缺核验模块。
- [x] 3. 从 `trigger_history.verify` 抽取两类共用的结构和逐项核验。复用 `_decisions`、`_structure`，使 `_change` 在点检路径使用 `assess_inspection`。只从内部固定两组模型、职责和规则，保持原维护入口签名和语义。分别批量查本稿及外稿错挂声明，缺号按区间记录，按设计 §4.3 隔离前值和旧损坏。
- [x] 4. 实现 `capture`、`inspection_history` 与 `_current`。一次查头号、批次和复核主键。调用 `_restore_with_items`、`snapshot`、`result_for` 核实同稿判断，按原顺序只返回点检，未适用隐藏值。受损整链隐藏序号，单项异常仅隔离该行。不存在适用点检时区分 `operator_pending`、`all_excluded`、`no_operator`。有适用点检时按原判断号及规范化字段推导 `empty/partial/filled/reconfirm_required`。
- [x] 5. 运行 `run_inspection_tests "$MT.test_inspection_history" "$MT.test_trigger_history" "$MT.test_asset_plan_triggers"`，要求全通过。
- [x] 6. 按本项文件提交 `Verify per-draft inspection evidence and isolate damaged history`。

### Task 4: 原子保存、清空与逐项重确认（I02、I06、I07、I11–I13、F3）

**Files** 修改 `asset_plan_inspections.py`、`tests/inspection_fixtures.py`，新建 `tests/test_inspection_writes.py`。

**Interfaces** 使用任务 1 的 `validate_inspection` 及任务 3 的 `capture`、`_current`。导出 `save_inspections(asset_id: UUID, *, draft_number: int, expected_review_number: int, expected_number: int, changes: tuple[TriggerChange, ...], actor: AbstractBaseUser, change_reason: str) -> InspectionResult`，复用 `TriggerChange(plan_item_id, action, values, remove=())`。

- [x] 1. 用 `self.applicable(self.o)`、`TIME` 和第 2 稿两项点检，覆盖分次补齐、漏传旧字段、明确移除、同文重申、恢复适用、他项复核、整项清空。混入重复行、布尔主键、跨稿、跨设备、未选、待判断、排除或维护行。反测维护入口。分别测试无效账号、空理由、空批、旧稿、过期复核、上限、待审、驳回、正式替代和受损行。用 `connection.execute_wrapper` 在计数器写入时注入 `DatabaseError`。

```python
def test_reassert_one(self): self.assertEqual(tuple(r.state for r in view.items), ("reconfirm_required", "filled"))
def test_cleared_then_applicable(self): self.assertEqual((row.state, dict(row.values)["frequency"]), ("empty", "daily"))
def test_mixed_batch(self): self.assertEqual(error.params["path"], "changes[1].plan_item_id")
def test_atomic(self): self.assertEqual((batches, entries, numbers), before)
def test_stale(self): self.assertEqual(error.params, {"draft_number": 1, "review_number": 2, "number": 1})
def test_no_cross_increment(self): self.assertEqual((maintenance.number, inspections.number), (1, 1))
def test_replaced(self): self.assertEqual(error.code, "inspection_stale_template")
```

- [x] 2. 运行 `run_inspection_tests "$MT.test_inspection_writes"`，预期缺保存入口。
- [x] 3. 仿 `save_triggers` 在原子事务内锁设备、计划、来源和有效账号。核对当前证据及版本，禁止用坏计数器给出刷新坐标。采用 `inspection_conflict`、`inspection_inconsistent`、`inspection_stale_template`、`inspection_number_exhausted`、`inspection_time_conflict`。拒绝非法版本号和无效账号，字段错误标 `changes[i].字段`。
- [x] 4. 从当前适用且可信的行逐个取走唯一主键，校验规范化参数和动作。用本项最后明确判断号决定重确认。全部校验成功后一次写批次、明细及独立计数器。前驱固定为本项上一动作。拒绝时间倒退和有条件递增未命中，事务内重读当前结果。失败不追加任何记录。
- [x] 5. 运行 `run_inspection_tests "$MT.test_inspection_writes" "$MT.test_trigger_writes" "$MT.test_exemption_writes"`，验证两侧编号、历史、豁免互不串改。
- [x] 6. 按本项文件提交 `Save inspection changes atomically and reconfirm only the affected item`。

### Task 5: 按号回看与紧邻上稿对照（I01、I08、I11、I12、F4）

**Files** 修改 `asset_plan_inspections.py`、`inspection_history.py`，新建 `tests/test_asset_plan_inspections.py`。

**Interfaces** 入口提供 `read_inspections(asset_id: UUID, *, draft_number: int | None = None, number: int | None = None) -> InspectionResult`，同时导出 `inspection_history`、`save_inspections` 和 `TriggerChange`。复用 `historical_items`、`PreviousDraft`、`PreviousMatch`。保存返回值与本稿默认查询保持一致。

- [x] 1. 依次保存两项、修改一项、重新复核和清空。验证按号还原当时未改的行、复核号、原作者、理由与前值。另存第 2 稿不选本项，第 3 稿重选，再测同号改职责、设备改号、上稿损坏、旧稿只读及晚批损坏。覆盖无稿、无效号、无设备和冻结结果。

```python
def test_missing_asset(self): self.assert_error("asset_not_found", read_inspections, uuid4())
def test_no_plan(self): self.assertEqual((view.draft, view.blockers), (None, ("draft_required",)))
def test_historical(self): self.assertEqual((past.number, past.review_number, row.state), (1, 1, "filled"))
def test_descending(self): self.assertEqual(tuple(b.number for b in history.batches), (3, 2, 1))
def test_skip_gap_forbidden(self): self.assertEqual((view.previous.draft_number, view.previous.matches), (2, ()))
def test_new_draft(self): self.assertEqual((view.number, view.review_number, row.state), (0, 0, "pending"))
def test_unavailable(self): self.assertEqual(view.previous.state, "unavailable")
```

- [x] 2. 运行 `run_inspection_tests "$MT.test_asset_plan_inspections"`，预期缺指定版本的读取入口。
- [x] 3. 默认查最新稿，指定稿用 `_require_version`，指定批次须为正整数，缺失报 `inspection_not_found`。按批冻结复核和可核实前缀，不能以当前判断替代。选中受损批次时报告 `inspection_inconsistent`。历史浏览保留安全诊断，无设备报 `asset_not_found`，无指定稿报 `plan_not_found`，默认查询无稿返回建稿提示。旧稿、指定批次和换版分别标 `old_draft`、`historical`、`template_replaced`。
- [x] 4. 仅查同设备前一稿，按任务编号对照本稿点检，比较来源变化。职责变更只列差异。真实清空不展示旧值。上稿损坏只标对照不可用，不能吞掉系统错误。保存后返回同一查询结果，整稿入口继续跳过对照。
- [x] 5. 运行 `run_inspection_tests "$MT.test_asset_plan_inspections" "$MT.test_inspection_history" "$MT.test_inspection_writes"`，要求全通过。
- [x] 6. 按本项文件提交 `Restore inspection batches and compare only the preceding selection`。

### Task 6: 让点检缺口改变整稿结论（I04、I09–I12、I15）

**Files** 修改 `asset_plan_readiness.py`、`readiness_results.py`、`tests/test_readiness_exemptions.py`、`tests/test_readiness_gaps.py`。新建 `tests/test_inspection_readiness.py`。

**Interfaces** 继续提供 `read_plan_readiness(asset_id: UUID) -> ReadinessReport`。内部 `summarize_plan(triggers: TriggerResult, exemption: ExemptionResult, order: tuple[int, ...], *, inspections: InspectionResult) -> ReadinessReport`。报告增加 `inspection_number: int | None`、`inspection_state: str`、`inspection_configuration_ids: tuple[int, ...]` 和 `inspection_reconfirm_ids: tuple[int, ...]`。

- [x] 1. 先修订旧预期。将 `test_operator_keeps_reason` 分为适用未填和填齐两个时点，保留原豁免核对。`test_external_only` 同时填齐两侧，共用日历仍分列。`test_resubmitted_partial` 断言日点检频次固定且首次时点待填，维护重确认后未齐顺序为 `(self.o, self.other)`。新测纯点检未豁免、有豁免、全排除、每班补录（排除日点检，维护全排除且已有有效豁免）、判断和缺参并存、正式换版、单侧或共同证据损坏。

```python
def test_judged_not_filled(self): self.assertEqual((r.maintenance, r.operator, r.inspection_state, r.state), ("已齐", "判断已齐", "仍需补录", "仍需补录"))
def test_no_leak_to_maintenance(self): self.assertEqual((r.configuration_ids, r.inspection_configuration_ids), ((), (self.o,)))
def test_both_calendars(self): self.assertEqual(r.external, ((self.m, "calendar"), (self.o, "calendar")))
def test_shift_complete(self): self.assertEqual((r.state, r.external), ("本阶段资料已齐", tuple((self.other_o, k) for k in ("calendar", "schedule", "overnight"))))
def test_reconfirm_once(self): self.assertEqual((r.inspection_reconfirm_ids, r.incomplete_ids.count(self.o)), ((self.o,), 1))
def test_inspection_damage(self): self.assertEqual((r.state, r.maintenance, r.inspection_number), ("无法核实", "已齐", None))
def test_common_damage(self): self.assertEqual((r.rows, r.maintenance, r.inspection_state), ((), "无法核实", "无法核实"))
```

- [x] 2. 运行 `run_inspection_tests "$MT.test_readiness_exemptions" "$MT.test_readiness_gaps" "$MT.test_inspection_readiness"`。先确认旧服务在点检未填时提前报齐或缺新结果字段。
- [x] 3. 在 `_read_once` 复用任务 3 的 `capture` 与 `_current`，与原复核主键和维护结果里的完整点检行逐一比对。禁止走上稿对照。共同来源不可信时沿用 `_unverified`，点检故障单列 `Problem("inspection", ...)`。保留数据库和非领域错误。
- [x] 4. 按设计 §5 扩展冻结结果，分离两组待办与分项优先级。各按稿内行序去重，历史、外部待核、豁免均单列。保留原判断与计数字段，适用时 `operator_note` 为“仅核对点检草稿，尚未批准执行”，其他为空。无稿分项默认 `not_applicable`，无点检为“无点检项”，全排除为“无适用点检项”。正式换版清空所有行动建议，保留可信事实。
- [x] 5. 重跑第 2 步及 `run_inspection_tests apps.maintenance`，要求旧用例仍验证原职责，只有后端专用例可跳过。
- [x] 6. 按本项文件提交 `Report inspection gaps separately and include them in plan readiness`。

### Task 7: 并发保存与一致读取（I13–I15、F5）

**Files** 修改 `readiness_consistency.py`、`tests/test_readiness_consistency.py`。新建 `tests/test_inspection_races.py`。若实际交错暴露回归，修正前述负责该行为的文件。验收后更新根目录 `STATUS.md`、本计划和 [Task 12 待办](2026-11-30-equipment-maintenance-backlog.md)。

**Interfaces** `ReadCoordinates` 追加 `inspection_number: int = 0`、`inspection_tail: tuple[int, int] | None = None`。保持 `_coordinates(asset_id: UUID) -> ReadCoordinates`、`ReadCoordinates.matches(self, report: ReadinessReport) -> bool`、`_checked_read(asset_id: UUID, read: Callable[[UUID], ReadinessReport]) -> ReadinessReport` 及现有公开接口。

- [x] 1. 在 `test_intermediate_report_must_match` 增加只改变点检号的伪旧报告。另测首次追加、连续两次变化、诊断结果重试、同号不同末批主键。参考 `test_readiness_races` 检查 SELECT、事务控制、无行锁及业务表不变。在同一模板数、相同非空分支下比较 1 与 2 个点检项、1 与 5 批历史的查询数。

```python
def test_stale_inspection_number(self): self.assertEqual((read.call_count, result), (2, fresh))
def test_keeps_changing(self): self.assertEqual((error.code, read.call_count), ("readiness_changed", 2))
def test_same_number_different_tail(self): self.assertNotEqual(before, after)
def test_bounded_queries(self): self.assertEqual((more_rows, more_batches), (baseline, baseline))
def test_read_only(self): self.assertEqual((rows_after, locking_sql), (rows_before, []))
```

- [x] 2. 运行 `run_inspection_tests "$MT.test_readiness_consistency" "$MT.test_inspection_races"`，预期旧坐标未检测点检变化。
- [x] 3. 在 `_coordinates` 加入计数器及末批主键和号，前后比较覆盖两个字段。`matches` 比对可核实的报告点检号。保持最多重读一次，异常同样核对。保留独立 PostgreSQL 只读可重复读、SQLite 读事务和调用方事务边界。
- [x] 4. 重跑第 2 步，SQLite 上只跳过 PostgreSQL 专用交错用例。
- [x] 5. 用 `TransactionTestCase`、`tests.catalog_fixtures.race/while_locked` 和 `tests.test_readiness_races.interleave` 测两连接。覆盖首批与后续同号不同项、维护与点检并行、复核/新稿/正式换版先提交、独立读和外层读途中追加批次。同步必须带超时，连接由各自线程关闭。写入调用任务 4 和既有维护服务。不得用休眠制造顺序。

```python
def test_same_number(self): self.assertCountEqual(outcomes, ["saved", "inspection_conflict"])
def test_different_roles(self): self.assertEqual((fresh.config_number, fresh.inspection_number), (1, 1))
def test_stale_writer(self): self.assertEqual((error.code, entries_after), (expected_conflict, entries_before))
def test_snapshot(self): self.assertEqual((during, fresh.inspection_number), (before, before.inspection_number + 1))
def test_enclosing_transaction(self): self.assertEqual(during, fresh)
```

- [x] 6. 按下节启动隔离 PostgreSQL。运行 `"$PY" manage.py test "$MT.test_inspection_races" "$MT.test_readiness_consistency" "$MT.test_trigger_races"`。并发用例必须实际执行。核对两类写入在相同复核下的最终值、变更顺序和无重复记录。任何回归先保留失败证据，再修复并重跑。
- [x] 7. 完成下节双库验收，记录实测通过、跳过、未解决项及迁移回退风险。只勾选已验证步骤，更新状态和待办。
- [x] 8. 按本项文件提交 `Verify inspection concurrency and keep readiness on one snapshot`。

## 最终验收与交接

1. SQLite 运行 `run_inspection_tests`、`"$PY" manage.py check --settings=config.test_settings`、`"$PY" manage.py makemigrations --check --dry-run --settings=config.test_settings`。记录发现、通过和跳过数，零失败、零系统问题、无迁移漂移。
2. PostgreSQL 16 用独立临时目录、私有 Unix socket 及空库启动，显式指定 `DB_HOST`、`DB_PORT`、`DB_NAME`、`DB_USER`、`DB_PASSWORD`、`ALLOWED_HOSTS=testserver,example.test`。先用 `psql` 核实 `SELECT current_database(), current_user, current_setting('data_directory')`，只连本轮隔离实例。再运行任务 7 的并发检查、`"$PY" manage.py check`、`"$PY" manage.py makemigrations --check --dry-run`、`"$PY" manage.py test`。要求零失败，无迁移漂移，只允许另一后端专用用例跳过。单独停机并确认进程与 socket 已退出。
3. 提交前运行 `./scripts/codex-check` 和 `git diff --check`。提交后运行 `git diff --check 2f4f826 HEAD`、`git status --short --branch`。独立审查整个分支及 I01–I15、F1–F5，发现缺陷先补失败测试，修复后复验。报告提交、跳过原因及剩余风险。0010 逆迁移将移除点检历史，已有数据时先评估并备份。正式执行、计划审批和远端发布留待各自授权。

## 2026-12-20 本地执行记录

| 检查 | 发现 | 通过 | 跳过 | 失败 |
| --- | ---: | ---: | ---: | ---: |
| 实施前 SQLite | 804 | 740 | 64 | 0 |
| SQLite 审查前 | 878 | 807 | 71 | 0 |
| PostgreSQL 16.15 并发和一致性专项 | 32 | 32 | 0 | 0 |
| PostgreSQL 16.15 审查前 | 878 | 877 | 1 | 0 |
| SQLite 修复后全量 | 883 | 812 | 71 | 0 |
| PostgreSQL 16.15 修复后全量 | 883 | 882 | 1 | 0 |

本阶段增加 79 项测试，含独立审查后新增的 5 项。两库跳过项均专属于另一后端。系统检查 0 个问题，迁移检查无差异。所有数据均来自隔离测试。逆迁移 0010 会删除三张点检表，已有记录时先评估并备份。

| 任务 | 首次验证到的失败 | 实现后验证 |
| --- | --- | --- |
| 1 | 缺少点检规则模块 | 点检、维护规则共 20 项通过 |
| 2 | 缺少模型和 0010 迁移 | 存储及跨版本迁移共 8 项通过 |
| 3 | 缺少点检读取和核验入口 | 历史与维护读取共 33 项通过 |
| 4 | 缺少点检写入契约 | 点检、维护和豁免写入共 42 项通过 |
| 5 | 缺少可按号查询的公开入口 | 点检读取、历史和写入共 36 项通过 |
| 6 | 适用点检未填也提前报齐 | 针对性测试 28 项通过。维护模块 SQLite 411 项通过、55 项跳过 |
| 7 | 旧坐标未发现点检号或末批变化 | 15 项一致性回归通过，另在 PostgreSQL 实测双连接交错 |

共用的 `TriggerHistory.number` 允许点检核验失败时返回空值。两类配置的锁定、字段准备和批量追加抽入 [configuration_writes.py](../../../apps/maintenance/configuration_writes.py)，规则、证据、编号与服务入口仍分开。

### 分支独立审查与修复

独立审查覆盖 `2f4f826..8e6e26e` 的 28 个文件及 F1–F5。审查者独立执行 SQLite 维护模块 479 项，417 通过、62 跳过。两项历史异常均通过合成数据复现。

1. 点检历史原先只隐藏不可信的顶层序号。修复后，计数器缺失或回退、批次错号、结构断裂时，仅保留从首批起连续且归属可信的记录。其余批次隐藏编号、人员、理由和参数。缺号区间受计数器上限约束。独立合规的后续整项保存仍能覆盖先前单项参数损坏。
2. 勾选来源损坏时，历史查询返回 `plan_inconsistent`。即使尚无批次，也不会再误报为可核实的零记录。

两组回归分别先失败 3 项和 2 项。修复后 55 项针对性测试和上表双库全量复验通过。审查后的修复由当前会话验证，未追加第二轮独立审查。临时实例已停机，未接触业务库或真实工作簿。
