# Task 12 第十二阶段设备计划整稿只读检查 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 查询一台设备最新勾选稿的维护、豁免、点检和外部待核资料，准确列出还要补什么，并保留编辑能力。

**Architecture:** Django 内部查询固定设备、稿和复核，调用现有的本稿核验逻辑，按勾选位置生成不可变报告。纯函数负责逐项缺口和结论，数据库读取单独保证一致性。沿用第八至十一阶段的数据表和写入规则。

**Tech Stack:** Python 3.12、Django 5.2、PostgreSQL 16、内存 SQLite，沿用仓库依赖。

**Spec:** [2026-12-20 已批准设计，R01–R15](../specs/2026-12-20-asset-plan-readiness-design.md)，批准提交 `91c5f11`。用户已确认本计划及当前会话逐项实施方式。六项开发已在本地完成。

## Global Constraints

- 只读当前最新稿。无历史参数、上稿继承、持久快照、业务写入、行锁、冻结、表或迁移。不改原四个写入口。
- 仅用合成数据与隔离库。无真实导入、审批、生效、点检执行配置、到期计算、派单、日历或 MES 请求，无新增页面、API、权限或依赖。
- 使用“仅核对本阶段资料”。按“无法核实 → 须重选 → 仍需补录 → 本阶段资料已齐”取首个命中结果。无稿单独处理。外部待核和历史提示不计入补录。
- 在 `codex/task12-asset-plan-readiness` 执行。文件路径相对 `apps/maintenance/`，命令从项目根运行。每项先写断言，确认预期红灯，再做最小实现。按指定路径提交，保持其他改动不动。

## Review Focus

- F1 设备展示编号改变，仍按 UUID 定位同一稿，报告展示新编号（任务 1）。
- F2 同名的日历引用缺口和日历待核不能互相覆盖，真实零基准不能报缺失（任务 2）。
- F3 失效旧理由与缺参数同时存在时，只提示补参数，不能诱导工程师撤回或重确认旧理由（任务 3）。
- F4 旧稿或外设备有同号判断时，不泄露来源人员与说明，也不误伤可核实的本稿判断（任务 4）。
- F5 外层事务已读过数据，检查不能改隔离级别、吞掉异常或提交调用方的改动（任务 5）。

---

## 文件与复验约定

- 新增 `asset_plan_readiness.py` 作为唯一查询入口与本稿读取适配层，`readiness_results.py` 定义冻结值对象及汇总函数，`readiness_consistency.py` 负责一致读取。既有核验模块只调用，不复制规则。
- 新增 `tests/test_asset_plan_readiness.py`、`tests/test_readiness_gaps.py`、`tests/test_readiness_exemptions.py`、`tests/test_readiness_integrity.py`、`tests/test_readiness_consistency.py`、`tests/test_readiness_races.py`。每项的 `r` 代表刚读取的报告。下列代码是测试名及核心断言的摘录，省略数据准备与读取语句，每个函数按文字前置条件独立建数据，不能共用另一测试的数据库状态。
- 测试基类用 `test_asset_plan_triggers.TriggerFixture`，默认第 1 稿按顺序为维护 `self.m`、点检 `self.o`。`expanded()` 新建第 2 稿并追加月度 `self.month` 和 Other `self.other`，会更新本稿行主键。使用 `test_trigger_rules.FIRST`、`TIME` 和真实保存服务。无需伪造外部核实结论。
- 先运行以下命令。虚拟环境可由 `PY` 指定，独立工作树没有 `.venv` 时先设置 `PY` 为主工作区的项目解释器绝对路径。SQLite 基线应发现 713 项，通过 658 项，跳过 55 项 PostgreSQL 专用测试。若基线变化先记录差异。

```sh
export PY="${PY:-./.venv/bin/python}" DEBUG=true PYTHONDONTWRITEBYTECODE=1
export MT=apps.maintenance.tests
run_readiness_tests() { "$PY" manage.py test --settings=config.test_settings "$@"; }
git status --short --branch
./scripts/codex-check
run_readiness_tests
```

### Task 1: 当前稿身份与逐项判断（R01、R02、R11、F1）

**Files** 新建 `asset_plan_readiness.py`、`readiness_results.py`、`tests/test_asset_plan_readiness.py`。

**Interfaces** 入口 `read_plan_readiness(asset_id: UUID) -> ReadinessReport`，内部 `_read_once(asset_id: UUID) -> ReadinessReport`。报告包含 `asset: AssetRef`、`draft_number/review_number/config_number/exemption_number: int | None`、`catalog_id: UUID | None`、`round_no: int | None`、`templates: tuple[TemplateRef, ...]`、`rows: tuple[ReadinessRow, ...]`、`maintenance_counts/operator_counts: Counts | None`、`state/maintenance/operator/scope: str`。模板记录 `template_id, number, current_number`。行记录 `position: int`、`item: ReviewedItem`。缺口、豁免及诊断字段随下列任务增加。全部冻结，集合使用元组。

- [x] 1. 用缺失 UUID、未建稿的新设备、默认稿、同号任务的新稿和改号设备分别编写下列断言。另测修改返回行抛出 `FrozenInstanceError`。R11 先在旧稿填写资料，另存后断言来源判断和配置均从零开始。

```python
def test_missing_asset(self): self.assert_error("asset_not_found", read_plan_readiness, uuid4())
def test_no_draft(self): self.assertEqual((r.state, r.draft_number, r.rows), ("draft_required", None, ()))
def test_pending(self): self.assertEqual((r.maintenance_counts.pending, r.operator_counts.pending), (1, 1))
def test_no_prior_values(self): self.assertTrue(all(x.item.origin is None for x in r.rows))
def test_new_selection(self): self.assertEqual((r.draft_number, r.review_number, r.config_number, r.exemption_number), (2, 0, 0, 0))
def test_renumbered(self): self.assertEqual((r.asset.id, r.asset.asset_code, r.draft_number), (self.asset.pk, "B", 1))
```

- [x] 2. 运行 `run_readiness_tests "$MT.test_asset_plan_readiness"`，预期缺少查询模块。
- [x] 3. 在入口模块用 `_require_asset` 和 `_versions(asset.id).first()` 定位最新稿。无稿时四个序号和分项计数均为 None，维护侧和点检均为 `not_applicable`。有稿时只执行一次 `trigger_history.capture(version)`，向 `asset_plan_triggers._read(asset, version, True, captured)` 和 `asset_maintenance_exemption._assess(asset, version, True, load_chain(asset, version), captured[0])` 传同稿同复核。不要调用两个带上稿对照的公开读入口。
- [x] 4. 在结果模块写 `summarize_plan(triggers: TriggerResult, exemption: ExemptionResult, order: tuple[int, ...]) -> ReadinessReport`。按 `_read` 返回的勾选行主键排列两类结果，一一核对成员和判断来源。复用 `Counts(pending, applicable, excluded)`。目录与模板取自已核实的 draft，未换版时当前号等于选定号。待判断项只列判断待办。未完成核验与汇总前保持保守结论，不提前返回“本阶段资料已齐”。
- [x] 5. 重跑第 2 步，要求全部通过。
- [x] 6. 按本项三个文件本地提交 `Read the latest verified plan and its ordered judgments`。

### Task 2: 参数缺口与外部待核（R03、R08–R10、F2）

**Files** 修改 `readiness_results.py`，新建 `tests/test_readiness_gaps.py`。

**Interfaces** `maintenance_row(position: int, trigger: TriggerRow) -> ReadinessRow`。在行上增加 `state: str | None`、`last_number: int | None`、`values: tuple[tuple[str, object], ...]`、`missing/external: tuple[str, ...]`。报告增加 `pending_ids, configuration_ids, reconfirm_ids, incomplete_ids: tuple[int, ...]` 和 `external: tuple[tuple[int, str], ...]`。空集合用 `()`。

- [x] 1. 在扩展稿内分别构造周项已齐但月项待判、季度项保存再补齐再清空、月度双触发缺读数后补零、重申适用且仍缺字段。校验另行复核点检和其他项不改变该行重确认状态。单独用周项和月项共用日历的两行验证跨行计数。下列 `row` 取对应主键的报告行，`p` 是该行主键。

```python
def test_mixed_pending(self): self.assertIn(self.month, r.pending_ids)
def test_quarterly(self): self.assertEqual(row.missing, ("first_due", "basis", "calendar"))
def test_filled_then_clear(self): self.assertEqual((row.state, row.missing, row.external), ("empty", ("rule",), ()))
def test_dual(self): self.assertEqual((dict(row.values)["frequency"], row.missing), ("monthly", ("baseline",)))
def test_dual_checks(self): self.assertEqual(row.external, ("calendar", "mes_mapping", "freshness", "counter_reset"))
def test_per_row(self): self.assertEqual([i for i, k in r.external if k == "calendar"], [self.m, self.month])
def test_zero_baseline(self): self.assertNotIn("baseline", row.missing)
def test_both_calendar_lists(self): self.assertTrue("calendar" in row.missing and (p, "calendar") in r.external)
def test_resubmitted_partial(self): self.assertEqual((row.state, r.incomplete_ids.count(p)), ("reconfirm_required", 1))
```

- [x] 2. 运行 `run_readiness_tests "$MT.test_readiness_gaps"`，预期缺少逐行缺口字段。
- [x] 3. 在 `readiness_results.py` 的 `maintenance_row` 中只为适用维护项读取 `TriggerRow` 已核实的值与最近操作号。保留 `empty/partial/filled/reconfirm_required` 及原始缺口顺序。重确认与缺字段可同时出现，空配置也保留已有固定频次。禁止根据值的真假重新判断是否缺失。
- [x] 4. 扩展 `summarize_plan`。待判断含两种职责，参数待办只含未填齐的适用维护项，重确认按状态单列。按原稿顺序取待办并集。外部按主键与类别去重，双触发必须保留 `("calendar", "mes_mapping", "freshness", "counter_reset")`。同一日历跨行分别列。每班、状态、厂家规则按 `TriggerRow.external` 原样投影。
- [x] 5. 运行 `run_readiness_tests "$MT.test_readiness_gaps" "$MT.test_trigger_rules" "$MT.test_trigger_writes"`，全部通过。
- [x] 6. 按本项文件本地提交 `Separate maintenance field gaps from external checks`。

### Task 3: 豁免与点检的独立结论（R04–R07、F3）

**Files** 修改 `readiness_results.py`，新建 `tests/test_readiness_exemptions.py`。

**Interfaces** `exemption_view(result: ExemptionResult) -> ExemptionView`，冻结字段为 `eligible: bool | None`、`state: str`、`action: str | None`、`reason/reference: str`、`history_number: int | None`。报告增加 `exemption: ExemptionView | None`、`maintenance_basis: str`、`operator_note: str`。由 `summarize_plan` 给出分项与整稿结论。

- [x] 1. 用 `self.save(replace(self.choice, item_ids=(self.daily,)), expected_number=1)` 建仅点检稿，按复核号 0 记录豁免。其余用例从 `test_exemption_writes.ExemptionFixture` 的已排除稿开始。依次验证记录、重申、重确认和撤回。另一组将 M01 改为适用并补齐 `TIME`，最后判断 O01。分别验证以下结果。有效豁免存在时单独复核点检，断言有效理由不受影响。

```python
def test_operator_only(self): self.assertEqual((r.maintenance, r.operator, r.state), ("已齐", "待判断", "仍需补录"))
def test_exemption_lifecycle(self): self.assertEqual(actions, (None, "reconfirm", None, "record"))
def test_operator_keeps_reason(self): self.assertEqual(r.exemption.reason, "仅需点检")
def test_obsolete(self): self.assertEqual((r.exemption.history_number, r.exemption.action, r.exemption.reason), (1, None, ""))
def test_parameters_still_needed(self): self.assertEqual(r.configuration_ids, (self.m,))
def test_only_operator_pending(self): self.assertEqual((r.maintenance, r.incomplete_ids), ("已齐", (self.o,)))
def test_external_only(self): self.assertEqual((r.state, r.external), ("本阶段资料已齐", ((self.m, "calendar"),)))
```

- [x] 2. 运行 `run_readiness_tests "$MT.test_readiness_exemptions"`，预期缺少豁免视图或独立结论。
- [x] 3. 对有适用项、仅余待判断、全排除或仅点检分别设置维护依据 `plan/pending/exemption`，适用优先并保留未决行。后一类且可记录时，仅 `recorded` 且有 `current` 才显示有效理由与依据。未记录或撤回提示 `record`，仍有资格且失效提示 `reconfirm`。失去资格的旧记录仅保留历史号和状态，绝不生成撤回待办。
- [x] 4. 维护按本侧待判断、参数缺口和设备级待办判“仍需补录”或“已齐”。点检为“待判断”“判断已齐”“无点检项”。当有适用点检时，`operator_note` 为“点检执行配置尚未交付”，否则为空。两侧无待办时整稿“本阶段资料已齐”，否则“仍需补录”。外部待核独立展示。
- [x] 5. 运行 `run_readiness_tests "$MT.test_readiness_exemptions" "$MT.test_readiness_gaps" "$MT.test_exemption_writes"`，全部通过。
- [x] 6. 按本项文件本地提交 `Distinguish current exemptions from historical reasons and pending inspections`。

### Task 4: 换版、损坏与安全提示（R11–R13、F4）

**Files** 修改 `asset_plan_readiness.py`、`readiness_results.py`，新建 `tests/test_readiness_integrity.py`。

**Interfaces** 报告增加 `problems: tuple[Problem, ...]`，元素为 `Problem(area: str, code: str, number: int | None, position: int | None)`。入口内部 `_unverified(asset: AssetRef, draft_number: int, code: str) -> ReadinessReport` 处理整稿来源或复核不可用情形。局部损坏由 `summarize_plan` 处理。

- [x] 1. 按 `test_asset_plan_triggers.ReadTests.test_template_replaced` 先驳回版本 2 再批准 3。分别模拟复核错属、同号外来复核、批准依据损坏、缺配置末批、豁免计数不符、换版与损坏并存，以及仅上稿的非依赖证据损坏。复用 `test_asset_plan_applicability`、`test_trigger_history`、`test_exemption_history` 的破坏方法，仅限合成库。

```python
def test_only_approved_replaces(self): self.assertEqual(states, ("仍需补录", "仍需补录", "须重选"))
def test_replaced_numbers(self): self.assertEqual((r.templates[0].number, r.templates[0].current_number), (1, 3))
def test_wrong_owner(self): self.assertEqual((r.state, r.rows, r.review_number), ("无法核实", (), None))
def test_equal_local_review(self): self.assertEqual(r, verified_local)
def test_redaction(self): self.assertNotIn("外设备特有说明", repr(r))
def test_damaged_tail(self): self.assertEqual((r.state, r.operator), ("无法核实", "待判断"))
def test_unused_prior_damage(self): self.assertEqual(r, before)
def test_database_error(self): self.assertRaises(DatabaseError, read_plan_readiness, self.asset.pk)
```

- [x] 2. 运行 `run_readiness_tests "$MT.test_readiness_integrity"`，预期损坏异常直接抛出或换版误报补录。
- [x] 3. 只映射 `plan_inconsistent/review_inconsistent`。不可核实的来源、人员、理由、参数、行和计数均不输出。设备不存在、其他校验错误和数据库错误原样抛出。把 `history_inconsistent`、`damaged`、当前适用行 `unverified` 定位至配置或豁免。隐藏损坏值，保留独立可信的点检和已核实明细。
- [x] 4. 按设计 §3.3 排优先级。整稿来源或复核异常两侧都“无法核实”。局部维护异常只影响维护与整稿。正式替代优先于普通缺口，保留旧版事实，新旧版本可对照，取消原稿编辑建议。冲突时损坏优先。
- [x] 5. 运行 `run_readiness_tests "$MT.test_readiness_integrity" "$MT.test_asset_plan_applicability" "$MT.test_exemption_history" "$MT.test_trigger_history"`，全部通过。
- [x] 6. 按本项文件本地提交 `Prioritize unverifiable evidence and effective template replacement`。

### Task 5: 同一时点读取与有界重试（R14、F5）

**Files** 新建 `readiness_consistency.py`、`tests/test_readiness_consistency.py`，修改 `asset_plan_readiness.py`。

**Interfaces** `consistent_read(asset_id: UUID, read: Callable[[UUID], ReadinessReport]) -> ReadinessReport` 包裹 `_read_once`。`_coordinates(asset_id: UUID) -> ReadCoordinates` 返回冻结的设备、最新稿、复核、配置、豁免及批准信息。`_checked_read(asset_id: UUID, read: Callable[[UUID], ReadinessReport]) -> ReadinessReport` 用于外层事务无法切换隔离级别的情形。

- [x] 1. 在 `TestCase` 外层事务内读取一次后插入测试改动。用真实查询加可控回调让第一次检查前后版本不同，第二轮稳定。再测连续变化、读取到暂时损坏、无稿转有稿以及调用方事务主动回滚。给 `_coordinates` 的每类变化独立用例，覆盖设备展示值、复核、配置、豁免及模板替代。隔离级别用 PostgreSQL 的 `SHOW transaction_isolation` 在调用前后比对，回滚后从数据库重读设备名称。

```python
def test_retry_then_stable(self): self.assertEqual((read.call_count, r), (2, after))
def test_retry_interim_damage(self): self.assertEqual(r, after)
def test_never_stable(self): self.assertEqual((caught.exception.code, read.call_count), ("readiness_changed", 2))
def test_outer_transaction(self): self.assertEqual((isolation_after, persisted_name), (isolation_before, original_name))
def test_no_draft_to_first(self): self.assertEqual(r.draft_number, 1)
```

- [x] 2. 运行 `run_readiness_tests "$MT.test_readiness_consistency"`，预期缺少一致读取模块。
- [x] 3. 在一致读取模块实现版本核对。按设备 UUID 和展示值、最新修订主键与号、目录和审批轮次、`review_for` 的主键与号、两计数器与末条主键和号、所引模板当前生效版的有序集合做比较。空稿也前后比较。使用关联查询、子查询和 `_current_numbers` 批量取数，不遍历历史发 SQL。
- [x] 4. 外层 PostgreSQL 事务和已关闭自动提交的连接不执行 `SET TRANSACTION`。在首尾信息相同且本轮报告的可信来源一致时才返回，包括“无法核实”。首次读到的损坏也参加前后版本核对，以区分真实损坏和读到不同版本。损坏报告仅校对可核实的来源字段。有变化时整体重读一次，第二次仍变抛 `ValidationError(code="readiness_changed")`。稳定的领域异常按任务 4 处理。不得捕获数据库和程序错误。
- [x] 5. 入口改为 `consistent_read(asset_id, _read_once)`。独立 PostgreSQL 查询在最外层 `transaction.atomic()` 内、首次业务 SQL 之前执行 `SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY`。SQLite 使用同连接读事务，已在事务内直接复用。外层版本核对的算法测试在两库直接调用 `_checked_read`。
- [x] 6. 重跑第 2 步并运行 `run_readiness_tests apps.maintenance`，要求零失败，仅后端专用用例可跳过。
- [x] 7. 按本项文件本地提交 `Read one consistent plan revision without changing caller transactions`。

### Task 6: 验证真实交错、只读性和查询增长（R14、R15）

**Files** 新建 `tests/test_readiness_races.py`。仅当回归暴露问题才修改对应的 `readiness_consistency.py`、`asset_plan_readiness.py` 或 `readiness_results.py`。收尾更新根目录 `STATUS.md`、本计划和 [Task 12 待办](2026-11-30-equipment-maintenance-backlog.md)。

**Interfaces** 仅测公开 `read_plan_readiness(asset_id: UUID) -> ReadinessReport`。测试辅助 `interleave(asset_id: UUID, write: Callable[[], object]) -> tuple[ReadinessReport, ReadinessReport]` 返回读取途中和提交后重查的两份报告。

- [x] 1. 用 `TransactionTestCase`、两个 Django 连接、`threading.Event` 和有超时的 future。在读连接首次业务 SELECT 后用 `connection.execute_wrapper` 同步，写连接提交后才继续读。独立测试新建首稿、新修订、逐项复核、配置、豁免、正式模板替代。全部使用真实保存服务。线程退出前关闭自己的连接，异常也释放事件，禁止依赖休眠。另测 PostgreSQL 外层读已发生后并发提交，必须经核对重试或显式要求刷新。
- [x] 2. 参考 `test_asset_plan_selection.SelectionQueryTests.business_rows` 和 `test_trigger_history.HistoryTests.test_bounded_queries`，在同样模板数、非空历史和相同类型分支下，分别增加行数和历史批次。记录两种后端的 SQL 与业务表快照。SQLite 验证读事务、同一报告不漂移、提交后重读，不要求并发写方穿过其读锁。

```python
def test_repeatable_read(self): self.assertEqual((during, fresh), (before, after))
def test_write_visible_next_read(self): self.assertNotEqual(before, fresh)
def test_no_business_writes(self): self.assertEqual(business_rows(), before_rows)
def test_no_row_locks(self): self.assertFalse(any("FOR UPDATE" in s or "FOR NO KEY UPDATE" in s for s in sql))
def test_query_growth(self): self.assertEqual((more_items, more_history), (baseline, baseline))
```

- [x] 3. 运行 `run_readiness_tests "$MT.test_readiness_races"`，再用隔离 PostgreSQL 运行 `"$PY" manage.py test "$MT.test_readiness_races"`。先确认每个写入确实提交，前后报告不同。已有实现若直接通过则保留回归，若失败先确认具体交错点并修复对应读取逻辑。
- [x] 4. SQL 仅允许 SELECT 及事务控制，核对无序号新增、无懒加载、后续可继续保存。完成下方双库验收并记录结果后更新状态和待办，逐项勾选实际通过的步骤。
- [x] 5. 按本项文件本地提交 `Verify read-only plan checks across concurrent commits and longer histories`。

## 最终验收与交接

1. 在项目根运行 `run_readiness_tests` 与 `"$PY" manage.py makemigrations --check --dry-run --settings=config.test_settings`。要求零失败、无迁移变化。SQLite 仅跳过 PostgreSQL 专用用例。
2. 单独启动临时 PostgreSQL 16 实例，使用私有 Unix socket。明确设置指向该实例的 `DB_HOST`、`DB_PORT`、`DB_NAME`、`DB_USER`、`DB_PASSWORD` 和 `ALLOWED_HOSTS=testserver,example.test`。先核对连接目标，再运行 `"$PY" manage.py check`、`"$PY" manage.py makemigrations --check --dry-run` 和 `"$PY" manage.py test`。要求并发测试实际执行，零失败，只有 SQLite 专用保护用例跳过。记录通过与跳过数，单独停机并确认退出。
3. 运行 `./scripts/codex-check`、`git diff --check 05f8076 HEAD` 和 `git status --short --branch`。独立复查整个分支，发现问题补回归再复验。报告实际提交、R01–R15 覆盖和剩余风险。未经新授权不推送、建 PR、合并或接触真实数据。

## 2026-12-20 本地执行记录

| 验证 | 发现 | 通过 | 跳过 | 失败 |
| --- | ---: | ---: | ---: | ---: |
| 实施前 SQLite 基线 | 713 | 658 | 55 | 0 |
| SQLite 全量 | 771 | 708 | 63 | 0 |
| PostgreSQL 16.15 全量 | 771 | 770 | 1 | 0 |

本阶段新增 58 项测试。前五项的回归覆盖查询入口、补录清单、独立结论、证据异常和有界重试。第六项在隔离 PostgreSQL 上执行全部 12 项并发与只读用例，SQLite 执行其中 4 项，跳过 8 项 PostgreSQL 专用用例。两库系统检查与迁移检查无异常。使用合成资料，未更改写入口或生产状态。
