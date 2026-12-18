# Task 12 第十一阶段逐设备维护项周期与触发配置 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 工程师可分次填写适用维护项的触发参数，逐项查看缺口，明确重确认或清空，按稿和配置号核对整批变更。

**Architecture:** 复用第八、九阶段的固定勾选稿和逐行判断。纯函数校验每项已知参数并区分待补字段和外部待核资料。每稿共用一个独立配置号，追加批次与变更行，按需还原当前和历史整稿。

**Tech Stack:** Python 3.12、Django 5.2、PostgreSQL 16、内存 SQLite，沿用项目锁定依赖。

**Spec:** [2026-12-18 已批准的第十一阶段设计](../specs/2026-12-18-asset-plan-triggers-design.md)

## Global Constraints

- 只实现内部 Django 服务。使用合成数据和隔离测试库。279 项仍为候选，70 台设备不导入。保持第八至十阶段接口、点检及豁免语义。
- 不接 MES、不推定工厂时区和日历、不推算到期或顺延、不批准、不派单、不通知、不新增权限、页面或外部接口。
- 写入仅限最新、可核实、未正式换版的稿内适用维护项。稿号从 1 起，预期复核号与配置号从 0 起，最大 2³¹−1。配置号仅在整批成功后加一。
- 除根目录文档外，下列代码路径相对 `apps/maintenance/`。在项目根设置 `PY` 为已安装锁定依赖的解释器路径，`export DEBUG=true`。每步先验证预期失败，再做最小实现并重测。只提交任务相关路径到本地分支。测试以 `tests/test_asset_plan_applicability.py` 的 `ApplicabilityFixture` 为起点，另用合成目录发布含周、月、Other 维护项和点检的模板。

## Review Focus

- 小数小时改成开机次数须重新校验整组。显式零读数与未知分开，拒绝布尔、非有限数和浮点误差（任务 1）。
- 带时区的首期时间保留原始偏移和时区依据。早于今天也不改写，引用齐全仍提示日历或排班待核（任务 1）。
- 其他项目在第 2 批改变时，第 1 批留下的同稿参数和原作者应可还原。待重确认时不能用漏传清空旧值（任务 4、5）。
- 错挂的同号批次或行不得成为本稿前条。缺失末批不能使清空前的值复活（任务 4）。
- 对方只改点检时，旧写请求仍须刷新。刷新后未受影响项目无需重确认（任务 5、6）。

---

### Task 1: 逐项校验与缺口清单（T03–T07、T09）

**Files** 新建 `trigger_rules.py`、`tests/test_trigger_rules.py`。

**Interfaces** 输入 `TriggerChange(plan_item_id: int, action: str, values: dict, remove: tuple[str, ...] = ())`。纯函数 `assess(cadence: ChecklistCadence, values: dict) -> Assessment` 返回冻结的规范参数键值对 `values`、`missing`、`external`。由 `validate_change(cadence, change: TriggerChange, previous: dict, *, needs_confirmation: bool) -> Assessment` 校验操作。动作仅 `save`、`reconfirm`、`clear`。错误为带 `path` 的 `ValidationError`。

- [x] 1. 写 `test_fixed_calendar`、`test_other_rules`、`test_shift_and_manufacturer`、`test_condition`。断言日周月不可改组，Other 未填时 `missing == ("rule",)`，季度缺 `first_due`、`basis`、`calendar`。每班填齐仍有排班和跨日归属待核，纯状态无需日期。遍历设计 §4 全部频次。
- [x] 2. 写 `test_runtime_and_dual`、`test_unit_change`、`test_aware_round_trip`、`test_explicit_removal`。断言 0 基准有效、500 小时仅示例、未知不能补零、1.5 次和 NaN 非法，保留过去的带时区时点。漏传旧值、同字段同时删填、未变普通提交和待重确认时普通保存均失败。
- [x] 3. 运行 `$PY manage.py test apps.maintenance.tests.test_trigger_rules --settings=config.test_settings`，确认缺少规则服务。按以上用例逐组红绿验证。首个用例从以下断言开始。

```python
def test_fixed_calendar(self):
    result = assess(ChecklistCadence.WEEKLY, {})
    self.assertEqual(dict(result.values)["frequency"], "weekly")
    self.assertCountEqual(result.missing, ("first_due", "basis", "calendar"))
    self.assertIn("calendar", result.external)
```

- [x] 4. 在 `trigger_rules.py` 实现 §4 的字段表和验证。规则用 `calendar/shift/condition/runtime/dual/manufacturer`。日历用 `frequency, first_due, basis, calendar`，每班另填 `shift, shift_basis` 并省略频次。状态用 `signal, source, condition, reset`。厂家用 `model, document, revision, page, underlying` 加底层规则。运行量用 `unit, threshold, baseline, sampled_at, source`，单位为 `hours/starts`。时间使用带时区 datetime，数值使用 int 或 Decimal。`Assessment.values` 使用不可变键值对，`previous` 使用上次完整参数。规范化后转无损文本保存（带偏移 ISO 时间、可用时的 IANA 时区名、十进制原值），校验时按字段还原，避免 JSON 浮点舍入。
- [x] 5. 按 §5 检查保留值与显式删除的并集覆盖旧字段。重确认允许同值或删除部分，清空仅限有值且不带参数。重跑第 3 步应全绿。
- [x] 6. 本地提交 `Validate partial maintenance trigger parameters and explain gaps`。

### Task 2: 三张受保护的空表（T14、T15）

**Files** 修改 `models.py`、`tests/test_exemption_storage.py`，新建 `migrations/0009_asset_plan_triggers.py`、`tests/test_trigger_storage.py`。

**Interfaces** 继承 `_History`。新增 `TriggerCounter(version, number)`、`TriggerBatch(version, asset_uuid, draft_number, number, review, review_number, actor, change_reason, created_at, item_count)`、`TriggerEntry(batch, plan_item, judgment, origin, previous, action, parameters)`。独立复核后增加 judgment 指向当批的 ApplicabilityItem，核对该行身份。origin 指向本行原判断的 ApplicabilityReview，previous 指向同一勾选行上次变更。parameters 为规范 JSON 对象。

- [x] 1. 写 `test_upgrade_preserves_reviews_and_exemptions`，断言 0008 的合成勾选、复核和豁免逐表不变，0009 仅增三张空表。`test_protection`、`test_constraints` 断言公开改删、删除被引用记录、重复编号、同批同行、非法动作及零号均失败。
- [x] 2. 运行 `$PY manage.py test apps.maintenance.tests.test_trigger_storage apps.maintenance.tests.test_exemption_storage --settings=config.test_settings`，确认缺少模型或表。
- [x] 3. 用 PROTECT、一稿一个计数器、稿内批号唯一、批内勾选行唯一、正数与动作约束实现存储。运行 `$PY manage.py makemigrations maintenance --name asset_plan_triggers --settings=config.test_settings`，检查无既有表数据变更。
- [x] 4. 重跑第 2 步，复现旧迁移测试把所有后续表算入 0008 的失败。将其断言限定在 0007 升至 0008，保留清理时恢复最新迁移。重跑两个模块及 `$PY manage.py makemigrations --check --dry-run --settings=config.test_settings`，要求通过且无漂移。
- [x] 5. 本地提交 `Protect per-draft trigger batches, item changes and counters`。

### Task 3: 当前勾选与可填写范围（T01–T04、T12、T17）

**Files** 新建 `asset_plan_triggers.py`、`trigger_results.py`、`tests/test_asset_plan_triggers.py`。

**Interfaces** 复用 `_require_asset`、`_require_version`、`_restore_with_items`、`review_for`、`snapshot`、`result_for` 和任务 1 的 `assess`。导出 `read_triggers(asset_id: UUID, *, draft_number: int | None = None, number: int | None = None) -> TriggerResult`。任务 4 接入历史号。冻结结果含三个版本号、写入阻止原因、按稿排列的维护行、点检判断和紧邻对照。每项含 `ReviewedItem`、状态、参数、待补字段、外部待核、上次变更及问题。

- [x] 1. 写 `test_missing_draft`、`test_mixed_roles`、`test_operator_only`、`test_excluded`、`test_template_replaced`。无稿返回三个零并提示建稿，指定错误分别报错。周维护项即使不在 `cadence_required` 也缺首期，待确认和排除行不可配置，不计点检。待审和驳回不冻结，正式替代冻结。
- [x] 2. 运行 `$PY manage.py test apps.maintenance.tests.test_asset_plan_triggers --settings=config.test_settings`，确认缺少读取服务。
- [x] 3. 遍历固定勾选明细，按责任与状态分别返回。无适用项区分尚待判断、全部排除、仅点检。适用但未填仍需维护计划。当前稿或复核损坏不得回退。
- [x] 4. 重跑第 2 步，断言读取只执行 SELECT，既有豁免资格和工单数不变。
- [x] 5. 本地提交 `Report maintenance configuration gaps independently of operator checks`。

### Task 4: 按批还原、单项依据和紧邻对照（T01、T09–T12、T15、T16）

**Files** 新建 `trigger_history.py`、`tests/test_trigger_history.py`，扩展 `trigger_results.py` 和 `asset_plan_triggers.py`。

**Interfaces** 使用任务 1–3 的规则、存储和当前读取。导出 `trigger_history(asset_id: UUID, *, draft_number: int | None = None) -> TriggerHistory`，含最新号、倒序批次、缺号区间和问题。每批记录复核号、操作者、时间、原因、变更行和前后值。任务 3 的 `number` 指定历史批号，使用当批复核与截至该批的每行末次操作。

- [x] 1. 用私有写入构造历史。写 `test_restore_at_number`、`test_only_adjacent_draft`、`test_only_resubmitted_item_needs_confirmation`。断言第 2 批只改 M02 时 M01 仍保留第 1 批作者。新稿从零开始，仅按相同 AssetTask 对照上稿。覆盖任务改号、设备改号、责任或模板变化、上稿清空、缺记录和损坏。
- [x] 2. 写 `test_missing_tail`、`test_moved_batch_and_entry`、`test_damaged_origin`。缺末批、单独丢计数器、错挂或前条关系错误阻止全稿续写。争议不显示参数、理由或人名。整稿完整但 M01 最后依据损坏仅影响 M01，早已有独立重确认或清空时可用后续结果。
- [x] 3. 运行 `$PY manage.py test apps.maintenance.tests.test_trigger_history --settings=config.test_settings`，确认缺失指定批次还原或核验行为。
- [x] 4. 一次查询固定独立序号和批次 ID，按该集合批量取变更与原复核，交叉检查设备、稿、批次、明细及前条。按复核序逐项核实最近明确判断，复用 `applicability_history._problem` 的单行校验。仅对当前复核强制完整快照，历史按实际依赖判断，缺大号段用区间。
- [x] 5. 合并当前与历史查询。以 `(plan_item_id, origin.number)` 判重确认，待判断或排除时旧参数只留在历史。清空不能退回旧值。上稿核验失败只返回对照不可用。重跑第 3 步应全绿。
- [x] 6. 本地提交 `Restore checked trigger history and isolate item-level evidence damage`。

### Task 5: 按稿原子追加与明确重确认（T02、T08–T15、T17）

**Files** 扩展 `asset_plan_triggers.py`，新建 `tests/test_trigger_writes.py`。

**Interfaces** 导出 `save_triggers(asset_id: UUID, *, draft_number: int, expected_review_number: int, expected_number: int, changes: tuple[TriggerChange, ...], actor: AbstractBaseUser, change_reason: str) -> TriggerResult`。从 `asset_plan_triggers.py` 导出 `TriggerChange` 并复用前四项服务。冲突报 `trigger_conflict` 并返回 `draft_number, review_number, number`，字段错误定位到 `changes[i]` 和具体字段。

- [x] 1. 写 `test_partial_batch_and_correction`、`test_reconfirm_or_clear`、`test_operator_refresh`。覆盖设计 §5 合成示例。验证补录点检的过期返回 `exc.params == {"draft_number": 1, "review_number": 2, "number": 1}`。复核号过期即使仅改点检也须刷新，刷新后旧判断仍有效。再次明确适用的行仅可重确认或清空，允许相同内容、明确删掉部分和排除后恢复。
- [x] 2. 写 `test_invalid_batch_is_atomic`、`test_counter_rollback`、`test_clock_boundaries`、`test_damaged_item_cannot_be_bypassed`、`test_no_side_effects`。混入外来、重复、点检、待确认、受损行或非法字段均零写入。触发计数器写失败也不留半批。等时允许，倒退拒绝。校验账号删除或停用、布尔号、上限、空原因、过期稿与模板替代。豁免、点检和工单保持原状。
- [x] 3. 运行 `$PY manage.py test apps.maintenance.tests.test_trigger_writes --settings=config.test_settings`，确认缺少写服务。
- [x] 4. 用 `transaction.atomic` 依次锁设备、计划、按 UUID 排序的模板和启用账号，锁后重取三个号。核对整稿与被改行后才写批次，批量追加明细，最后有条件推进计数器。未经核验的前条不能清空或重确认。任何异常回滚。重跑第 3 步和任务 1–4 的模块应全绿。
- [x] 5. 本地提交 `Save atomic trigger changes under one shared configuration number`。

### Task 6: 竞争顺序、查询次数与交接（T13、T16、全量验收）

**Files** 新建 `tests/test_trigger_races.py`，扩展 `tests/test_trigger_history.py`。按失败证据修正任务 3–5 的实现。更新本计划、根目录 `CONTEXT.md`、`STATUS.md`、[数据字典](../../data-dictionary/2026-12-03-current-model-baseline.md)和[任务清单](2026-11-30-equipment-maintenance-backlog.md)。

**Interfaces** 调用任务 3–5 的查询和保存，复用 `tests/catalog_fixtures.py` 的 `race(first, second)` 和 `while_locked(first, second)`，用 `CaptureQueriesContext` 核对只读查询。

- [x] 1. 写 `test_disjoint_items_share_counter`、`test_review_race`、`test_new_draft_race`、`test_template_approval_race`、`test_disable_actor_race`。独立连接观察锁等待与两种先后顺序。不同项同预期号只能成功一次，后者返回当前三个号。先写成功的证据仍能按号回看。
- [x] 2. 写 `test_bounded_queries`、`test_read_during_commit`。固定模板数，增加项目、步骤与批次后 SELECT 数量不增长。读取中另一连接提交须看到一致结果，不能误报损坏。
- [x] 3. 在私有 PostgreSQL 运行 `$PY manage.py test apps.maintenance.tests.test_trigger_races apps.maintenance.tests.test_trigger_history`。对已通过的新断言用局部测试替身反证去掉关键锁或逐行读取会失败。仅对复现问题最小修正，恢复后重跑全绿。
- [x] 4. 逐项核对 T01–T17。执行下列双后端验收，记录实测数量、回退风险和剩余依赖。请求独立整分支复核，新增问题先写回归测试。
- [x] 5. 本地提交 `Verify trigger concurrency, query bounds and phase eleven acceptance`。

## 独立审查后的回归

- [x] T03、T09 补 `test_omission_cannot_disable_runtime`。保存和重确认时遗漏已选双触发规则均拒绝，明确切回日历仍可保存。
- [x] T15 补 `test_same_draft_moved_entry`。独立核对批次复核明细，防止同稿中两个适用项目错挂后错误沿用参数。
- [x] T07 补 `test_dst_gap_cannot_poison_configuration`。写前验证时间往返，拒绝不存在的当地时点，保留重复时段的两种有效偏移。
- [x] T09、T15 补 `test_before_never_skips_a_damaged_clear` 和 `test_unrelated_damaged_review_row_does_not_hide_history`。前值只取直接前条，旧判断按项核实，当前判断仍完整检查。
- [x] T08 补 `test_invalid_remove_identifies_the_field_to_correct`。删除清单类型错误定位到 `remove`。

## 双后端验收

内存 SQLite 的前三条命令加 `--settings=config.test_settings`。隔离 PostgreSQL 16 单独初始化临时目录和私有 Unix 套接字，禁用 TCP，显式指定 `DB_NAME, DB_USER, DB_HOST, DB_PORT, DB_PASSWORD` 和 `ALLOWED_HOSTS=testserver,example.test`。启动、探活、运行检查及停止分别核实。不使用业务数据库。

```sh
$PY manage.py check
$PY manage.py makemigrations --check --dry-run
$PY manage.py test
./scripts/codex-check
git diff --check main HEAD
```

系统检查零问题，迁移无漂移，两端测试零失败，分别报告后端专属跳过及实际执行数。项目检查通过，差异无空白错误。回退 0009 会删除三张表，已有记录必须先评估并备份。远端操作另按项目授权范围处理。
