# Task 12 第十五阶段设备计划整稿模拟送审 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让工程师提交一台设备的完整计划，审查人据固定快照退回或记录模拟核对完成，保留修改前后的每轮证据。

**Architecture:** 每设备计划独立计轮，轮次保存不可变的整稿内容和独立的归属凭据，决定另存。沿用计划写入锁序保护五个编辑入口，在锁内重读送审条件。把历史快照与当下来源分别核验，最后统一开放三个只读查询和两个写入服务。

**Tech Stack:** 沿用 Python 3.12、Django 5.2、PostgreSQL 16、内存 SQLite 和项目测试工具，无新增依赖。

**Spec:** [已审定设计 S01–S12](../specs/2026-12-20-asset-plan-simulated-review-design.md)，`d336000`。基线 `main@15f4d85`。实施前通读设计、本计划、`AGENTS.md`、`CONTEXT.md` 与 `STATUS.md`。

## Global Constraints

- 送审仅处理一个设备 UUID 的最新整稿。历史查询只按设备及指定轮次定位。维护、维护豁免和操作点检一起核对。禁止回退旧稿、接收调用人提供的快照或把旧计划预检设为前置条件。
- 仅“本阶段资料已齐”可送。内部缺项、须重选、需重确认、证据损坏均阻断。逐项冻结外部待核并单列总数，核对完成仍保留。每个公开结果显示“仅模拟核对，未批准、未生效、不可派工”。
- 每计划从第 1 轮跨稿递增，最多一轮待审，至多一个终结决定。只能有理由退回或模拟核对完成。两者都解锁。同人分步和不同人操作都允许，新动作只接受已保存且启用的账号。待审模板被新版替代时只能退回，重选后新稿重新判断。
- 只用合成数据和隔离库。无正式审批、生效、工单、调度、通知、导入、外部系统、生产权限、页面和对外 API。不得触及实际业务库或工作簿。
- 在 `codex/task12-phase-fifteen` 逐项 TDD 和独立提交，保留原工作区与分支。未获授权不发布。每项先看到指定失败，再最小实现、通过、整理复跑。测试基础设施故障不算红灯。

## Review Focus

- F1 同一任务当前配置来自第 1 批，末批只改了另一行。必须保存本行实际操作者与变更理由（任务 2）。
- F2 两台设备恰有同号待审轮，旧客户端混用轮次标识。不能结束别人的待审，也不能暴露对方内容（任务 3、7）。
- F3 送审到解锁未改任何业务计数，之前打开的五类保存请求仍须刷新（任务 4、7）。
- F4 退回后先改值再改回，或重申同文并重确认相同参数。即使流水号增加也不能重送（任务 5、7）。
- F5 新稿已移除旧模板，查历史期间该模板换版。仍须显示旧模板当时值和同一读取时点的现行版（任务 8、9）。

---

## 文件地图与执行约定

路径相对 `apps/maintenance/`，仓库根路径用 `/` 前缀标识。`models.py` 和 `migrations/0011_plan_simulation.py` 存轮次、计数与决定。`simulation_snapshot.py` 固定证据，`simulation_chain.py` 核对归属与锁，`simulation_changes.py` 比较修改。`simulation_preparation.py` 判断能否送审，`simulation_writes.py` 保存送审与决定，`simulation_history.py` 对照历史和当前，`simulation_consistency.py` 保证同一次读取，`asset_plan_simulation.py` 为模拟送审唯一公开入口。先测试内部函数，九项完成前不开放部分工作流。新增测试均在 `tests/`，复用已有合成夹具。每项列明维护范围，不提前改其他模块。

以仓库根目录为起点。每个新终端先执行下列环境和函数设置，基线测试在实施前执行一次。命令 `sim_tests storage chain` 依次选中 `tests/test_simulation_storage.py` 和 `tests/test_simulation_chain.py`。基线 978 项，SQLite 886 通过、92 跳过，PostgreSQL 977 通过、1 跳过。

```sh
export PY=/Users/louiswang/Maintenance/TPM/.venv/bin/python DEBUG=true PYTHONDONTWRITEBYTECODE=1
export MT=apps.maintenance.tests
sim_tests() {
  local suffix
  local -a labels
  labels=()
  for suffix in "$@"; do labels+=("$MT.test_simulation_$suffix"); done
  "$PY" manage.py test --settings=config.test_settings "${labels[@]}"
}
git status --short --branch
./scripts/codex-check
"$PY" manage.py test --settings=config.test_settings
```

各段 Python 只展示测试方法名和关键断言。由该步指定的夹具、调用、异常和查询填充局部量。`TestCase` 验证一般行为，迁移及跨连接测试用 `TransactionTestCase`。只在合成库用 `_writer` 构造损坏证据。测试代码不依赖未交付的后续任务。发生预期错误时验证 `ValidationError.code`、可定位的 `params` 以及行数和状态不变。所有正整数版本或主键按字段范围严格验证，拒绝布尔值。每项按下列方式提交，`files` 是本项列出的实际文件路径和本计划组成的 shell 数组，使用仓库相对路径，不带 `/` 前缀，`message` 取末步文字。只在对应验证通过后勾选。

```sh
git add -- "${files[@]}" && git diff --cached --check -- "${files[@]}" &&
git commit -m "$message" -- "${files[@]}"
```

### Task 1: 持久化独立轮次，保留现有稿和证据（S01、S12）

**Files:** 修改 `models.py` 和 `/docs/data-dictionary/2026-12-03-current-model-baseline.md`，新建 `migrations/0011_plan_simulation.py`、`tests/test_simulation_storage.py`。

**Interfaces:** 三表继承 `_History`，外键均 `PROTECT`。`PlanReviewCounter(plan, asset_uuid, number)` 以计划一对一保存末号。`PlanReviewRound(plan, version, asset_uuid, draft_number, number, state, submitted_by, submitted_at, payload, digest)` 单独固定设备、计划和稿，`payload` 用 JSONField，`digest` 为 64 位十六进制文本。`PlanReviewDecision(round, asset_uuid, number, action, actor, decided_at, note)` 对轮次一对一。账号关联现有用户，时间取服务端。`state` 仅 `pending/returned/checked`，决定 `action` 仅后两者。

- [x] 1. 仿 `tests/test_inspection_storage.py`，带已保存的勾选、复核、维护、点检和豁免历史从 `0010_operator_inspections` 升级，比较旧表全量行。使用历史模型或在退到 0010 前建立夹具，结束恢复叶节点。另测非正号、同计划同号、双待审、双决定、非法状态、空退回理由、公有增删改和删除受保护来源。

```python
def test_upgrade(self): self.assertEqual((before == after, new_counts), (True, (0, 0, 0)))
def test_second_pending(self): self.assertRaises(IntegrityError, insert_second_pending)
def test_unique_decision(self): self.assertRaises(IntegrityError, insert_second_decision)
def test_direct_update(self): self.assertRaises(ValidationError, PlanReviewRound.objects.update, state="checked")
def test_protected(self): self.assertRaises(ProtectedError, delete_referenced_actor)
```

- [x] 2. 运行 `sim_tests storage`，预期缺少轮次模型。
- [x] 3. 在 `models.py` 定义上述字段、正数检查、状态白名单、每计划轮号唯一、`state="pending"` 条件唯一和退回说明非空约束。测试用独立保存点隔离每次约束失败。旧计划不建计数行，零表示从未送审。
- [x] 4. 运行 `"$PY" manage.py makemigrations maintenance --name plan_simulation --settings=config.test_settings`，核实只新增三表及相关约束。数据字典记录 0011、首次送审前的空表语义、回退丢锁和历史的备份要求。
- [x] 5. 运行 `sim_tests storage` 和 `"$PY" manage.py makemigrations --check --dry-run --settings=config.test_settings`，预期通过且无漂移。
- [x] 6. 提交 `Store protected asset plan simulation rounds and decisions`。

### Task 2: 固定整稿快照和逐项真实依据（S01–S04、S10、F1）

**Files:** 新建 `simulation_snapshot.py`、`tests/simulation_fixtures.py`、`tests/test_simulation_snapshot.py`。

**Interfaces:** `capture_candidate(asset_id: UUID) -> Candidate`，含 `report: ReadinessReport`、`snapshot: Snapshot | None`、`problem: str`。`Snapshot` 为冻结值对象，含 `header, rows, exemption, external`，嵌套字典只读、数组转元组。`pack(snapshot: Snapshot) -> tuple[dict, str]`，`unpack(payload: dict, digest: str) -> Snapshot`。`header.asset` 用现有 `AssetRef`。行提供 `position, plan_item_id, task_key, source, judgment, config, external`，`source` 为 `SelectionSource`，`judgment.status` 为既有判断值，`config` 可空，存在时含 `number, actor_id, change_reason, values` 等实际批次字段。`external` 汇总为有序的 `(plan_item_id, 类别)` 元组，引用从该行配置读取。

- [x] 1. 从 `tests.inspection_fixtures.InspectionFixture` 派生 `SimulationFixture`。`ready() -> None` 用 `add_other()` 建第 2 稿，周维护适用、日点检排除、Other 点检适用。维护填 `tests.test_trigger_rules.TIME`，点检填 `dict(TIME, rule="shift", shift="A", shift_basis="交接前")`。另用 `expanded()` 让第 2 批只改月维护。测试双触发含零基准、小数、带时区首次时点、厂家条件信号、禁止点检运行量、原判断继承、有效及失效豁免。篡改格式、摘要、行序、归属、计数和重复键，包含重算摘要后的畸形内容。

```python
def test_order(self): self.assertEqual(tuple(r.position for r in snap.rows), (1, 2, 3))
def test_excluded(self): self.assertEqual((snap.rows[1].judgment.status, snap.rows[1].config), ("excluded", None))
def test_external(self): self.assertEqual(snap.external, ((self.m,"calendar"),(self.other_o,"calendar"),(self.other_o,"schedule"),(self.other_o,"overnight")))
def test_row_origin(self): self.assertEqual((cfg.number, cfg.actor_id, cfg.change_reason), (1, self.peer.pk, "首批依据"))
def test_round_trip(self): self.assertEqual(unpack(*pack(snap)), snap)
def test_exact_values(self): self.assertEqual((values["baseline"], str(values["threshold"]), values["first_due"].tzinfo.key), (0, "12.500", "Asia/Shanghai"))
def test_invalid_snapshot(self): self.assertEqual(exc.code, "simulation_snapshot_invalid")
```

- [x] 2. 运行 `sim_tests snapshot`，预期缺少 `capture_candidate`。
- [x] 3. 使用 `asset_plan_readiness._read_once` 读取最新整稿。非“本阶段资料已齐”无候选快照。用 `_restore_with_items`、`applicability_history.snapshot`、`trigger_history` 和 `inspection_history` 的 `capture/verify`、`exemption_history.load_chain/verify_chain` 按同稿同复核取证。以 `plan_item_id` 和各行 `last_number` 对回该批实际明细及原判断，核验引用和 ID，不能用整稿末批替代。无当前豁免只保存适用状态、失效提示和序号。对齐失败返回 `problem="evidence_inconsistent"` 且无快照。
- [x] 4. 逐字段落实设计第 5 节的快照表，稿头含全部版本号、非空记录 ID、设备展示值及计数。送审人、时间和轮号由任务 6 的轮次头提供，决定另存。格式版本 1，复用 `trigger_rules.encode/decode` 和点检规则，按字段还原 UUID、时间和 Decimal。保留数组顺序，按键排序，对紧凑 UTF-8 JSON 计算 SHA-256 完整性校验。解码独立校验类型、数量、唯一性、关联、适用状态、规则、必填与外部清单，禁止依赖当前库补值。
- [x] 5. 运行 `sim_tests snapshot` 及 `"$PY" manage.py test --settings=config.test_settings "$MT.test_inspection_readiness" "$MT.test_readiness_integrity"`，全部通过。
- [x] 6. 提交 `Freeze complete simulation evidence with item-level provenance`。

### Task 3: 判定哪一轮可信、何时必须停写（S05、S10、S12、F2）

**Files:** 新建 `simulation_chain.py`、`tests/test_simulation_chain.py`，扩充 `tests/simulation_fixtures.py`。

**Interfaces:** `RoundKey(asset_id: UUID, number: int, round_id: int)`，`read_chain(asset_id: UUID) -> Chain`。内部 `Chain(head, latest, pending, entries, missing_ranges, problem)` 保留可核实记录，`latest/pending` 为对应轮次对象或 `None`。`checked_snapshot(row: PlanReviewRound) -> Snapshot` 核对任务 2 的内容与轮次头。`simulation_chain.py` 顶层只引用模型和基础类型，函数内导入 `unpack`，避免经整稿服务循环导入编辑入口。`assert_editable(asset_id: UUID, expected_round: int) -> Chain` 在调用端持有设备和计划锁时使用。`next_number(head: int) -> int` 单独检查上限。

- [x] 1. 用 `_writer` 和任务 2 的 `pack` 造第 1 轮已退回、第 2 轮待审。分别删除末轮、挪动稿外键、错挂决定、删计数、伪造待审带决定、两台同轮号、损坏快照内容并测试极大缺口。真实无历史时接受 0，拒绝 `True`、负数、小数及字符串。

```python
def test_no_history(self): self.assertEqual((chain.head, chain.pending, chain.problem), (0, None, ""))
def test_missing_tail(self): self.assertEqual(chain.missing_ranges, ((2, 2),))
def test_wrong_owner(self): self.assertEqual(exc.code, "simulation_inconsistent")
def test_bad_payload_still_locked(self): self.assertEqual(exc.code, "simulation_locked")
def test_limit(self): self.assertEqual(exc.code, "simulation_exhausted")
```

- [x] 2. 运行 `sim_tests chain`，预期缺少 `read_chain`。
- [x] 3. 取本计划、固定设备 UUID 或稿关系指向本设备的轮次、计数及决定，双向核对归属、稿号、时间、决定号/动作及理由。只允许末轮待审。按相邻轮号和独立计数推导缺失区间，不遍历巨大空洞。单看末号不能证明历史连续，错挂不能消失为无历史。
- [x] 4. 链损坏拒写 `simulation_inconsistent`，待审拒编辑 `simulation_locked`，已解锁而预期号不同报 `simulation_conflict`。内容损坏独立报 `simulation_snapshot_invalid`，不改变已核实的锁。仅新开轮次时拒绝 `head == 2**31-1`，将测试中的 `MAX_ROUND` 临时调小验证末轮仍能终结。
- [x] 5. 运行 `sim_tests storage snapshot chain`，全部通过。
- [x] 6. 提交 `Verify simulation ownership, continuity and pending state`。

### Task 4: 让全部五个编辑入口服从同一把锁（S05、S07、S08、S11、F3）

**Files:** 修改 `asset_plan_drafts.py`、`asset_plan_applicability.py`、`asset_plan_triggers.py`、`asset_plan_inspections.py`、`configuration_writes.py`、`asset_maintenance_exemption.py`。新建 `simulation_changes.py`、`tests/test_simulation_edits.py`。

**Interfaces:** `save_asset_plan_draft`、`save_applicability`、`save_triggers`、`save_inspections`、`save_exemption` 新增仅限关键字参数 `expected_round: int = 0`，返回值不变。两类配置透传给 `lock_configuration`。`selection_key(rows: Iterable[SelectionSource]) -> tuple` 供建稿和重送共用。`simulation_changes.py` 只依赖来源类型，快照类型用 `TYPE_CHECKING` 延迟引入，避免与写入口形成循环导入。在 `save_asset_plan_draft` 比较 `_restore(...).items` 与 `preview.items`。

- [x] 1. 用任务 3 的夹具分别构造可成功的换勾选、复核、维护、点检、豁免更正。各跑无轮次、待审、刚退回、核对完成、链损坏五种状态。对比业务行，不允许锁定时先创建任务或批次。另测 B 设备可写，原稿同源重排、只换原因、首次送审前同源建稿，及五个入口的原账号规则。

```python
def test_all_pending(self): self.assertEqual(codes, ["simulation_locked"] * 5)
def test_no_side_effects(self): self.assertEqual(after, before)
def test_delayed_edit(self): self.assertEqual(stale_codes, ["simulation_conflict"] * 5)
def test_reordered_after_return(self): self.assertEqual(exc.code, "simulation_selection_unchanged")
def test_disabled_editor(self): self.assertEqual(accepted, [True, True, False, False, False])
```

- [x] 2. 运行 `sim_tests edits`，预期旧入口接受了待审保存或不认识 `expected_round`。
- [x] 3. 在设备、计划锁之后，模板和账号锁之前调用 `assert_editable`。首次建稿在设备锁内处理无计划情形。保留稿号、复核号及各自批号检查。勾选和适用性继续检查账号存在，配置和豁免继续检查启用。共享配置检查接收预期轮号，两个调用点均传入。
- [x] 4. 选定来源键用规范任务键、目录项主键、模板 UUID、版本和模板项位置，排序忽略勾选顺序。比较前先沿用原来源校验。首次送审后，若与当前稿同源同选择，在 `_append` 前拒绝重复建稿。换版或改选沿用原新稿清空判断的语义。
- [x] 5. 运行 `sim_tests edits chain` 及 `"$PY" manage.py test --settings=config.test_settings "$MT.test_asset_plan_drafts" "$MT.test_asset_plan_applicability" "$MT.test_trigger_writes" "$MT.test_inspection_writes" "$MT.test_exemption_writes"`，全部通过。
- [x] 6. 提交 `Guard every plan editor against pending and stale simulation rounds`。

### Task 5: 给出送审条件和重送差异（S01–S03、S07–S10、F4）

**Files:** 修改 `simulation_changes.py`，新建 `simulation_preparation.py`、`tests/test_simulation_preparation.py`。

**Interfaces:** `has_changes(previous: Snapshot, current: Snapshot) -> bool`。`prepare_once(asset_id: UUID) -> Preparation`，冻结结果含 `report, latest_key, state, locked, edit_round, expected, changed, external, blockers, scope`。无历史时 `state="none"`、`latest_key=None`，链不可信时 `state="unverified"` 且锁定。`expected: SubmissionVersion | None` 仅可提交时给出，含 `asset: AssetRef, plan_id, coordinates: ReadCoordinates, templates, evidence_digest, latest_key, state`。`edit_round` 为最新已终结轮号或 0，待审或链不可信时为 `None`。内部 `evaluate(asset_id: UUID, chain: Chain, candidate: Candidate) -> Preparation` 供任务 6 复用。

- [x] 1. 覆盖无稿、最新空稿或损坏而旧稿齐全、点检待判、缺日历引用、仅外部待核、需重确认、模板换版、无点检、仅点检、全排除及豁免记录/撤回/失效。分别改判断说明、班次依据、豁免引用。重申同文再确认、改值再还原、同值小数不同精度、只改设备名称、换模板或勾选，验证重送判定。

```python
def test_blocked(self): self.assertIsNone(blocked.expected)
def test_external_only(self): self.assertEqual((len(p.external), p.blockers, p.edit_round), (4, (), 0))
def test_pending(self): self.assertEqual((p.locked, p.edit_round, p.expected), (True, None, None))
def test_exemption(self): self.assertEqual(can_submit, [True, False, False, True])
def test_reverted(self): self.assertIn("simulation_unchanged", p.blockers)
def test_damaged_prior(self): self.assertEqual((same_source.expected, changed_source.changed), (None, True))
```

- [x] 2. 运行 `sim_tests preparation`，预期缺少 `prepare_once`。
- [x] 3. 按 `selection_key` 匹配，比较结论、判断说明、规范参数和依据、当前豁免理由与引用。用 `trigger_rules.encode(values, compare=True)` 比较数值和带偏移及区名的时间。忽略操作人、批号、操作时间、流水 ID、变更说明与展示名。首次到期和采样时间是业务参数，必须参与比较。只比最近终结轮。快照损坏时独立还原其可信原稿选择与本稿比较，只有可证实的勾选或模板变化才允许重送，其余返回人工核实提示。
- [x] 4. 汇合第 2、3 项证据、`readiness_consistency._coordinates` 以及原始引用模板版本。保留原检查状态和问题位置。按整稿状态核对两侧资料、维护与有效豁免互斥及最新计数可信。点检侧“无点检项”“无适用点检项”均可满足门槛，不能硬性要求点检状态等于“已齐”。豁免测试数组依次对应已记录、待重确认、已撤回、恢复适用且维护配齐。送审版本包含完整内容校验值以识别同号异值。未变、待审、计数耗尽或损坏均不给送审版本，不隐式写入。
- [x] 5. 运行 `sim_tests preparation snapshot edits`，全部通过，另断言结果在事务外访问无额外 SQL。
- [x] 6. 提交 `Report eligibility and require a substantive change before resubmission`。

### Task 6: 在短事务内送审并冻结编辑（S01、S02、S05、S11、S12）

**Files:** 新建 `simulation_writes.py`、`tests/test_simulation_submit.py`、`tests/test_simulation_write_races.py`。

**Interfaces:** `submit_plan_review(asset_id: UUID, *, expected: SubmissionVersion, actor: AbstractBaseUser) -> RoundReceipt`，`RoundReceipt(key: RoundKey, state: str, external_count: int | None, scope: str)`。`lock_actor(actor: AbstractBaseUser) -> None` 重用 `catalog_versions._check_actor` 后锁定数据库中的启用账号。

- [x] 1. 用任务 5 的 `expected` 首送，逐一改变设备展示值、稿、复核、维护、点检、豁免、目录批准、模板和轮次后重放，含嵌套布尔号冒充 1。验证无稿或不齐时不能伪造版本送审、同轮重复、未保存/删除/停用账号、第二设备仍可编辑、末号耗尽、插入轮次后计数失败回滚。
- [x] 2. 用 `tests.catalog_fixtures.race/while_locked` 和独立 PostgreSQL 连接测试双送审，以及送审分别和五个编辑入口、换版、停用账号的先后次序。仅标记需要 PostgreSQL 的测试，SQLite 仍运行普通业务测试。每个方向使用新设备或独立测试，先让竞争操作具备单独成功条件。保存先提交则过期送审失败，送审先提交则编辑被锁，模板仍可换版，账号仍可随后停用。

```python
def test_submit(self): self.assertEqual((receipt.key.number, receipt.state, receipt.external_count), (1, "pending", 4))
def test_replay(self): self.assertEqual(exc.code, "simulation_locked")
def test_stale(self): self.assertEqual(exc.code, "simulation_conflict")
def test_submit_rollback(self): self.assertEqual((round_count, counter_count), (0, 0))
def test_two_submitters(self): self.assertCountEqual(outcomes, ["pending", "simulation_locked"])
def test_editor_waits(self): self.assertEqual(exc.code, "simulation_locked")
def test_disable_first(self): self.assertEqual(exc.code, "invalid_actor")
```

- [x] 3. 运行 `sim_tests submit` 和文末 `pg_sim_tests write_races`，预期缺少送审函数。以下 PostgreSQL 命令都须先按文末启动并核实私有实例，结束或中断时单独停机。
- [x] 4. 使用 `transaction.atomic`，按 `_lock_asset`、`AssetPlan.objects.select_for_update()`、`read_chain`、`_lock_sources((), current)`、`lock_actor` 顺序。核对最新稿及其全部模板，拒绝损坏链和重复待审。严格检查嵌套版本类型和范围，锁内重新 `capture_candidate/evaluate`。不一致报 `simulation_conflict`，版本本身非法报 `invalid_simulation_version`，业务阻断返回具体原因和刷新提示。
- [x] 5. 只用锁内证据 `pack`，保存 `pending` 轮次，初次插入计数，否则按旧号条件更新恰好一行，失败整笔回滚。同一事务内不另开只读快照。不可吞掉数据库错误或重试写操作。
- [x] 6. 运行 `sim_tests submit preparation edits` 和 `pg_sim_tests submit write_races`。全部通过，真实竞争用例无跳过。
- [x] 7. 提交 `Submit one verified plan snapshot under the asset lock`。

### Task 7: 退回或核对完成，解锁后修订重送（S05–S12、F2–F4）

**Files:** 修改 `simulation_writes.py`、`tests/test_simulation_write_races.py`，新建 `tests/test_simulation_decisions.py`。

**Interfaces:** `decide_plan_review(asset_id: UUID, *, key: RoundKey, action: str, actor: AbstractBaseUser, note: str = "") -> RoundReceipt`，`action` 只收 `returned` 或 `checked`。若快照损坏但可明确退回，回执的 `external_count` 为 `None`，不伪造零项。

- [x] 1. 覆盖同人分步与不同人操作，空白/含 NUL 理由、未知动作、无效账号、同号跨设备、重放、上一轮决定延迟。原稿仅订正班次依据后重送，核对完成后原样重送应拒绝。再换模板、重选建第 3 稿，确认无旧判断，补齐后送第 3 轮。验证已生效替代、来源损坏、快照损坏只能退回，仅有模板草稿或设备展示值变化仍可核对完成，链损坏两者都拒绝。插入决定后模拟状态更新失败。检查解锁前后五个入口和原计数不变的旧请求。
- [x] 2. 增加 PostgreSQL 退回与核对竞争、模板替代与核对、停用与两个决定的双向等待。先核对后换版保留原决定，先换版只能退回。停用先提交不留决定，决定先提交保留历史。

```python
def test_return_reason(self): self.assertEqual(saved.note, "请订正 O01 的班次依据")
def test_wrong_key(self): self.assertEqual((exc.code, decisions), ("simulation_conflict", 0))
def test_changed_basis(self): self.assertEqual((draft_numbers, round_numbers), ([2, 2, 3], [1, 2, 3]))
def test_checked(self): self.assertEqual((receipt.state, receipt.external_count, p.locked, orders), ("checked", 4, False, 0))
def test_only_return(self): self.assertEqual((failure.code, receipt.state), ("simulation_return_only", "returned"))
def test_rollback(self): self.assertEqual((row.state, decisions), ("pending", 0))
def test_decision_race(self): self.assertEqual((wins, decisions, pending), (1, 1, 0))
```

- [x] 3. 运行 `sim_tests decisions` 和 `pg_sim_tests write_races`，预期缺少决定服务。
- [x] 4. 复用任务 6 锁序，按 UUID 一起锁定当前稿和待审原稿所涉模板，比较设备、轮号、主键和唯一待审头。退回理由去首尾空白后非空，核对说明可空，非法输入不写。退回不依赖成功还原当前稿或快照。核对完成必须复验 `checked_snapshot` 与当前 `capture_candidate` 的全部证据和批号，在去除展示值后按编码值严格比较（含时区标识），比较时仅忽略设备号、名称，保留设备 UUID。不能套用“待审不可再送”来禁止核对。
- [x] 5. 同事务内新增决定并以 `pk` 与 `state="pending"` 条件更新一行，失败回滚。禁止改写快照、改原稿、清除待核或创建工单。复查终态后修订重送、原稿其他行不变、换版必须改选及任务 3 的末轮终结。
- [x] 6. 运行 `sim_tests decisions submit edits preparation` 及 `pg_sim_tests decisions write_races`，核对所有并发分支和最终行数。
- [x] 7. 提交 `Return or complete a simulation without activating the plan`。

### Task 8: 按设备回看历史，区分当时内容和当前变化（S04、S05、S08–S10、F2、F5）

**Files:** 新建 `simulation_history.py`、`tests/test_simulation_history.py`。

**Interfaces:** `history_once(asset_id: UUID) -> ReviewHistory`，含 `entries, missing_ranges, problems, scope`。`detail_once(asset_id: UUID, *, number: int) -> ReviewDetail`，含 `summary, snapshot, current, problems, scope`。摘要含任务 3 的键、稿号及各批号（含 `draft_number, inspection_number, external_count`）、提交人和时间、待核数、状态、决定人和时间、说明。`current` 按设计第 5 节返回当前设备、稿、计数、原模板版本对照、整稿状态与来源核验状态。

- [x] 1. 通过服务建立两轮、退回理由和新稿，改号改名，换掉旧模板后再将旧模板升版。造空历史、未知轮、外设备同号、打断中间轮、篡改快照或原始凭证。核对查询及原整稿检查、旧计划预检在待审期间无写入、无行锁、无延迟取值。

```python
def test_history(self): self.assertEqual([e.key.number for e in history.entries], [2, 1])
def test_no_fallback(self): self.assertEqual(exc.code, "simulation_not_found")
def test_renamed(self): self.assertEqual((old.snapshot.header.asset.asset_code, old.current.asset.asset_code), ("A", "A2"))
def test_removed_template(self): self.assertIn((self.key, 1, 2), old.current.templates)
def test_source_damage(self): self.assertEqual((detail.snapshot, detail.current.source_state), (original, "当前来源无法核实"))
def test_payload_damage(self): self.assertEqual((detail.snapshot, detail.summary.external_count), (None, None))
```

- [x] 2. 运行 `sim_tests history`，预期缺少历史接口。
- [x] 3. 核对 `read_chain`，按轮倒序列可信摘要与缺失区间。详情只定位指定设备和正整数轮次，拒绝布尔号及未知轮。归属有疑问只显示安全诊断，不能暴露对方操作者、内容或理由。完整性异常时不隐藏其余可信轮次。
- [x] 4. 用 `checked_snapshot` 读取当时值，不从当前资料重建。另用原稿、固定复核与相应历史批次及豁免引用核验当时来源，区分后续正常修订和来源损坏。当前整稿独立读取。按原模板集合逐个核实当前生效版，含已移除模板，无法核实时只在当前侧提示。
- [x] 5. 运行 `sim_tests history decisions chain`，全部通过，`assertNumQueries(0)` 遍历返回结果不追加查询。
- [x] 6. 提交 `Keep historical submission evidence separate from live changes`。

### Task 9: 统一公开服务和读事务，完成端到端验收（S01–S12、F5）

**Files:** 新建 `simulation_consistency.py`、`asset_plan_simulation.py`、`tests/test_simulation_service.py`、`tests/test_simulation_read_races.py`。按需调整 `simulation_preparation.py` 和 `simulation_history.py` 以携带内部读取依据。更新 `/STATUS.md`。

**Interfaces:** `consistent_read[T](asset_id: UUID, *, number: int | None, read: Callable[[], Observation[T]]) -> T`。`Observation[T]` 含 `value: T` 与本次实际使用的 `evidence: SimulationCoordinates`。唯一入口导出 `prepare_plan_review(asset_id: UUID) -> Preparation`、`plan_review_history(asset_id: UUID) -> ReviewHistory`、`read_plan_review(asset_id: UUID, *, number: int) -> ReviewDetail`、任务 6、7 的两个原签名以及需要的值类型。

- [x] 1. 从公开模块运行设计第 2 节的 P-100 示例。合成目录加入 M01（月度维护）和 O01（Other 点检），前两稿选择不同来源，第 3 稿复核 5 次，前四次在配置前完成，末次明确两项适用。分别保存 2 批维护和 4 批点检，每次依据不同，最后一批使用完整日历、班次和交接依据。第 1 轮退回，点检第 5 批订正后第 2 轮核对完成。断言“仅模拟核对，未批准、未生效、不可派工”出现在所有公开结果，且无执行资格字段。
- [x] 2. 仿 `tests/test_legacy_races.py` 用事件暂停查询，让另一连接提交建稿、送审、决定、模板替代或改号。独立读取见旧全貌，外层事务变化重读。覆盖前后相同而中间诊断含不同原始计数、末批或决定，持续变化、手动关闭自动提交、嵌套回滚、业务异常不重试。线程等待限 10 秒，取结果限 20 秒，关闭线程连接。

```python
def test_example(self): self.assertEqual((first.draft_number, first.inspection_number, second.inspection_number, second.external_count), (3, 4, 5, 4))
def test_single_view(self): self.assertEqual((during, during == fresh), (before, False))
def test_middle_changed(self): self.assertEqual((observations, result), (2, fresh))
def test_churn(self): self.assertEqual((attempts, exc.code), (2, "simulation_changed"))
def test_manual_sqlite(self): self.assertTrue(in_transaction and all(in_transaction))
def test_caller_state(self): self.assertEqual((autocommit, isolation, rolled_back), (original_mode, original_level, True))
```

- [x] 3. 运行 `sim_tests service read_races` 和 `pg_sim_tests service read_races`，预期缺少公开模块或一致读保护。
- [x] 4. 参照 `legacy_consistency.consistent_batch`。PostgreSQL 独立读第一条业务 SQL 前设置 `SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY`。SQLite 在 `atomic` 内读，已有事务复用，手动关闭自动提交也要验证实际事务。不得替调用人提交、回滚或修改隔离级别。
- [x] 5. PostgreSQL 已有事务或关闭自动提交时，比较读取前、生成结果实际使用的中间证据和读取后坐标。涵盖 `_coordinates` 的原始计数、末条 ID、计数行存在性、设备和稿、独立轮号、轮次归属/状态/摘要、决定及原稿所用模板当前版。包括损坏、空历史与未命中，不能只对比公开的空值。变化时整体重读一次，仍变化报 `simulation_changed`。稳定错误原样返回。保留 `prepare_once/history_once/detail_once` 的调用签名，三者共用内部取证函数，封装 `Observation` 后再取 `.value`。只有公开读入口做一致性重读，写入不重试。
- [x] 6. 运行 `sim_tests service read_races` 和 `pg_sim_tests service read_races write_races`。确认所有适用测试通过，PostgreSQL 并发用例实际执行。
- [x] 7. 完成文末双库验收，按 S01–S12 和 F1–F5 记录实际结果、迁移回退风险和剩余边界至 `STATUS.md`，运行 `./scripts/codex-check` 和 `git diff --check`。
- [x] 8. 提交 `Expose consistent whole-plan simulation services and verify both backends`。

## 双库执行和独立验收

1. 在同一终端中运行。任务 6、7、9 的并发红灯和绿灯使用此流程。保留 `DEBUG=true` 及 `PY`、`MT` 设置。仅用新建私有目录、Unix 套接字及合成测试库。启动步骤单独执行，任一命令失败先排查，禁止改用默认连接。

```sh
export PG_BIN=/opt/homebrew/opt/postgresql@16/bin
export DB_HOST="$(mktemp -d /private/tmp/tpm-p15-db.XXXXXXXX)"
export DB_PORT=55595 DB_USER="$(id -un)" DB_NAME=tpm_p15 DB_PASSWORD="" ALLOWED_HOSTS=testserver,example.test
test -n "$DB_HOST" && test -d "$DB_HOST" &&
"$PG_BIN/initdb" -D "$DB_HOST/data" -U "$DB_USER" -A trust -E UTF8 --locale=C &&
"$PG_BIN/pg_ctl" -D "$DB_HOST/data" -l "$DB_HOST/server.log" -o "-h '' -k $DB_HOST -p $DB_PORT" -w start
```

2. 单独建空库并核对实际实例。保证 Django 继承同一环境，`pg_sim_verify` 不通过不得执行测试。下面的 PostgreSQL 命令显式传入 `--settings=config.settings`，Django 自动创建测试库。

```sh
"$PG_BIN/createdb" -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" "$DB_NAME"
pg_sim_verify() {
  local identity
  test -n "$DB_HOST" && test -S "$DB_HOST/.s.PGSQL.$DB_PORT" || return 1
  identity=$("$PG_BIN/psql" -XAt -v ON_ERROR_STOP=1 -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -c "SELECT current_database(), current_user, current_setting('data_directory'), inet_server_addr() IS NULL, current_setting('server_version_num')::int / 10000") || return 1
  test "$identity" = "tpm_p15|$DB_USER|$DB_HOST/data|t|16"
}
pg_sim_tests() {
  local suffix
  local -a labels
  labels=()
  for suffix in "$@"; do labels+=("$MT.test_simulation_$suffix"); done
  pg_sim_verify && "$PY" manage.py test --settings=config.settings "${labels[@]}"
}
pg_sim_verify
```

3. 任务 9 和审查修复后分别执行全量验收。两库发现总数一致，零失败，系统检查零问题，无迁移漂移。只允许另一个后端专属用例跳过。记录通过、跳过及原因，不能把跳过计入通过。

```sh
"$PY" manage.py check --settings=config.test_settings &&
"$PY" manage.py makemigrations --check --dry-run --settings=config.test_settings &&
"$PY" manage.py test --settings=config.test_settings
pg_sim_verify &&
"$PY" manage.py check --settings=config.settings &&
"$PY" manage.py makemigrations --check --dry-run --settings=config.settings &&
pg_sim_tests
```

4. 无论成败单独停止本次实例，验证 PID 文件和套接字均消失。再次启动使用新目录。不要对未知服务执行停机操作。

```sh
"$PG_BIN/pg_ctl" -D "$DB_HOST/data" -m fast -w stop &&
test ! -f "$DB_HOST/data/postmaster.pid" && test ! -S "$DB_HOST/.s.PGSQL.$DB_PORT"
```

5. 全部提交后复核 `git diff --check 15f4d85 HEAD`、`git status --short --branch`。请独立审查者按设计、S01–S12 和 F1–F5 检查 `15f4d85..HEAD` 全部分支，重点看私有写入绕过、错挂及锁顺序。发现问题逐条先补失败测试、修正、复测和独立提交，重跑双库。交接记录最终提交、未解决风险和模拟边界，保留分支。

## 独立审查与回归

设计审定记录为 `d336000`，用户批准以 `08e11ed` 的计划在当前会话逐项开发。9 项任务按序独立提交为 `6769f7a`、`150888d`、`8085423`、`16b21f8`、`f661edb`、`2687282`、`6fefa7a`、`24651f8`、`ff0d261`。58 步已执行。

独立审查覆盖 `15f4d85..ff0d261` 的全部 32 个文件，按 S01–S12 与 F1–F5 核对。没有严重问题，6 项重要问题各自先复现、再修正和提交。修复后由实现者跑回归与双库全量验收，未安排第二轮独立审查。

| 修复 | 失败时的风险 | 回归证据 |
| --- | --- | --- |
| `67abc3c` | 时间回拨后写成不可用的轮次链 | 首轮早于建稿、重送早于上轮决定、决定早于送审均返回 `simulation_clock_conflict`，事务回滚，恢复后可再次操作 |
| `d538fed` | ORM 转换账号 ID 导致错误归属 | 送审和决定拒绝布尔、字符串等非法主键，保存锁内核验过的账号 ID |
| `ee0a3df` | 模型实例可经 `save_base` 改写历史 | 新三表均拒绝直接插入与覆盖，服务仍可受控写入 |
| `f6e6920` | 重新计算摘要后，内部互相矛盾的凭证仍可显示 | 核对判断唯一性、复核号和来源 ID、分职责配置明细及同批元数据 |
| `28474ed` | 原勾选关联损坏导致外层事务无法查看可信快照 | 用原快照列出当时的两份模板，单列“当前来源无法核实” |
| `af123bf` | 前后坐标相同仍可能读到过期决定、计数或未命中 | 对比查询实际使用的稿、计数行、末条、轮次、决定和原模板现行版。中间值异常时重试一次，持续不稳定给出刷新提示 |

第 9 项完成时两库各发现 1,072 项，SQLite 通过 948、跳过 124，PostgreSQL 通过 1,071、跳过 1。修复新增 13 项回归。修复后在 `af123bf` 两库各发现 1,085 项。

| 后端 | 通过 | 仅另一后端适用 | 失败 | 本期新增通过 |
| --- | ---: | ---: | ---: | ---: |
| 内存 SQLite | 961 | 124 | 0 | 75 |
| 私有 PostgreSQL 16.15 | 1,084 | 1 | 0 | 107 |

新增测试包括 32 项 PostgreSQL 并发和事务用例。两库系统检查零问题，迁移无漂移。已核对并停止私有临时实例，确认 PID 文件和套接字消失。全部使用合成数据，不涉及真实导入。

- 边界判断一。生产身份认证、职责分离、正式批准、生效及派工仍独立设计。若把模拟核对当作现场批准，将缺少授权和职责分离保障。
- 边界判断二。内部校验能识别冲突，具备写入权限者同步改写所有数据与校验记录仍需独立审计和备份。单凭快照可能误信伪造历史。
- 暂缓的低优先级问题。每次编辑仍会读取本设备全部历史快照，轮次积累后内存占用和持锁耗时可能增加。后续可按实际数据量评估分离轮次链校验和内容加载。
