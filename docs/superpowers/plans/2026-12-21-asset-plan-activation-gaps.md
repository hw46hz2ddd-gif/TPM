# 第十六阶段 · 设备计划正式生效前的只读缺口检查 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 工程师输入设备 UUID，即可知道最新稿逐项缺什么、为何阻断、应补什么，并看清与末轮模拟送审的业务差异及来源变化。

**Architecture:** 从现有整稿核验中保留可信事实，分别生成本稿清单和末轮对照。在同一次受保护的读取内组装不可变结果，最后开放一个 Django 内部函数。沿用原判断、规则、快照和历史核验，不要求当前稿可送审。

**Tech Stack:** 现有 Python 3.12、Django 5.2、SQLite 内存测试库、PostgreSQL 16 隔离测试库，无新依赖。

**Spec:** Task 12 [第十六阶段已审定设计](../specs/2026-12-21-asset-plan-activation-gaps-design.md)（`7830564`，批准记录 `9be58f6`）。执行前通读设计和本计划。**用户已批准计划，八项实施、独立审查和双库验收已完成。** [查看审查与整改](#独立审查与整改)

## Global Constraints

- 只读检查最新稿。另列与最近一次模拟送审的差异。旧结论不沿用。
- 调用方不能传旧稿号、替代快照、已核实标记或临时证明。重复查询随当前可信数据而变，不保存清单。
- 每个适用项目的外部待核都是正式生效前必须核实的缺口。第十五阶段允许带外部待核模拟送审的规则保持。
- 正式审批、权限、审计尚未核验。仅供补资料，未批准、未生效、不可派工。
- 不新增审批、状态流转、写入、签字、证据上传、历史表、迁移、锁稿、真实数据导入、页面或对外 API。
- 不接入日历、排班、厂家档案、信号或 MES，不计算到期日、宽限期和派工。
- 两库业务查询均不加行锁、无隐式建档、计数补建或决定写入。变化则整体重读一次，仍变化提示刷新，不展示拼接结果。
- 只用合成资料及隔离库。在 `codex/task12-phase-sixteen` 逐项 TDD，保留原工作区和已有分支。本计划不含推送、PR 或合并。

## Review Focus

- F1 固定频次清空参数后仍有目录默认频次。区分“已清空”和“从未填写”，日历仍待核（任务 1、2）。
- F2 仅另一行续写到末批，原行重申同一判断。保留本行实际来源，单列待重确认（任务 6）。
- F3 两稿批号相同、任务键仅前导零不同。识别所属稿，避免错配和漏报换稿（任务 5、6）。
- F4 模板已替代且某侧计数损坏。先核查损坏，保留重选提示，不给出原位补录建议（任务 3）。
- F5 读取中快照载荷短暂损坏，前后摘要相同。必须识别中间取证变化，稳定损坏才降级（任务 7）。

---

## 验收索引

| 设计 | 任务 | 主要可观察断言 |
| --- | --- | --- |
| G01 | 1、3、4、8 | 未知设备报错，无稿只列建稿，未送审不报新增，新稿缺项不回退 |
| G02 | 2、8 | P-100 共用 C1，内部 0、外部 4、涉及 2，保留原送审规则 |
| G03 | 2、3、8 | 补日历引用仅消一条内部项，拒绝手工消项 |
| G04 | 1、3、5 | 仅点检及全排除的豁免生命周期、冲突与覆盖范围 |
| G05 | 1、2、3 | 判断、重确认、缺字段与排除同时存在，顺序、并集和可信范围正确 |
| G06 | 2 | 八类外部核验、厂家分支、零值、点检限制 |
| G07 | 4、6、8 | 四种模拟状态、锁和正式条件与资料结论分开 |
| G08 | 5、6、8 | 班末改交接后再改回，显示名、精度、时区处理各异 |
| G09 | 5、6 | 跨稿匹配、步骤增删、责任与单位变化、版本和实际批号 |
| G10 | 3、4、6、7 | 仅生效替代触发重选，待审先退回，已移除模板仍核对现行版 |
| G11 | 1、3、6 | 单侧损坏限域，共用复核或稿失效两侧停报，未知不算零或移除 |
| G12 | 4、5、6 | 链、快照、来源分层核验，历史单独损坏不污染本稿 |
| G13 | 7、8 | 真实并发、调用者事务、瞬变和两次上限 |
| G14 | 8 | 全路径只读、无放行标志、无延迟查询、原业务回归 |

## 文件地图和执行方法

下列文件和任务路径相对 `apps/maintenance/`。任务 1 在 `asset_plan_readiness.py` 取事实。任务 2、3 的 `activation_items.py`、`activation_current.py` 生成逐项和设备级结果。任务 4 在 `activation_baseline.py` 核实历史。任务 5、6 用 `activation_fields.py` 比较业务字段，`activation_comparison.py` 解释来源和对照范围。任务 7 的 `activation_consistency.py` 保护读取，任务 8 的 `asset_plan_activation_gaps.py` 是唯一新公开入口。各文件就地定义自己的冻结数据类，集合均为元组。测试文件均新建，另行注明的既有文件只改列明部分。

在第十六阶段工作树根目录运行。先读 `AGENTS.md`、`CONTEXT.md`、`STATUS.md`，确认分支和基线。每个终端先载入以下函数，`gap_tests activation_items` 选中 `apps.maintenance.tests.test_activation_items`，无参数跑全量。每项末步使用所列命令提交本项文件，文件名相对上述目录。

```sh
export PY=/Users/louiswang/Maintenance/TPM/.venv/bin/python DEBUG=true PYTHONDONTWRITEBYTECODE=1
gap_tests() {
  local part
  local -a labels
  labels=()
  for part in "$@"; do labels+=("apps.maintenance.tests.test_$part"); done
  "$PY" manage.py test --settings=config.test_settings "${labels[@]}"
}
gap_commit() {
  local message="$1" file
  shift
  local -a files
  files=()
  for file in "$@"; do files+=("apps/maintenance/$file"); done
  git add -- "${files[@]}" && git diff --cached --check -- "${files[@]}" &&
  git commit -m "$message" -- "${files[@]}"
}
git status --short --branch
./scripts/codex-check && gap_tests
```

计划编写时的 SQLite 基线为 1,085 项，961 通过、124 跳过。以下代码只列测试方法名与关键断言。局部量由该步夹具和被测函数产生。普通测试用 `TestCase`，并发和事务边界用 `TransactionTestCase`。复用 `tests/simulation_fixtures.py` 的 `SimulationFixture`、`SHIFT` 和 `tests/test_trigger_rules.py` 的 `TIME`、`FIRST`。仅在测试中用 `_writer` 构造损坏。每项按示例逐例循环红灯、最小实现、绿灯，整理后复跑该项整组。首例应因所列新接口缺失而失败，后续应因指定断言失败。环境错误不算红灯。

<details>
<summary>隔离库命令（任务 7、8 和审查修复后使用）</summary>

在同一终端使用上文环境。每次验收新建实例。每块单独执行，失败先排查，禁止切换默认库。

1. 启动仅监听私有 Unix 套接字的 PostgreSQL 16。

```sh
export PG_BIN=/opt/homebrew/opt/postgresql@16/bin
export DB_HOST="$(mktemp -d /private/tmp/tpm-p16-db.XXXXXXXX)"
export DB_PORT=55596 DB_USER="$(id -un)" DB_NAME=tpm_p16 DB_PASSWORD="" ALLOWED_HOSTS=testserver,example.test
test -n "$DB_HOST" && test -d "$DB_HOST" &&
"$PG_BIN/initdb" -D "$DB_HOST/data" -U "$DB_USER" -A trust -E UTF8 --locale=C &&
"$PG_BIN/pg_ctl" -D "$DB_HOST/data" -l "$DB_HOST/server.log" -o "-h '' -k $DB_HOST -p $DB_PORT" -w start
```

2. 建空库并核对目录、用户、库名、连接方式和版本。`pg_gap` 先验身份，再由 Django 创建测试库。

```sh
"$PG_BIN/createdb" -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" "$DB_NAME"
verify_gap_db() {
  local actual
  test -n "$DB_HOST" && test -S "$DB_HOST/.s.PGSQL.$DB_PORT" || return 1
  actual=$("$PG_BIN/psql" -XAt -v ON_ERROR_STOP=1 -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -c "SELECT current_database(), current_user, current_setting('data_directory'), inet_server_addr() IS NULL, current_setting('server_version_num')::int / 10000") || return 1
  test "$actual" = "tpm_p16|$DB_USER|$DB_HOST/data|t|16"
}
pg_gap() {
  local part
  local -a labels
  labels=()
  for part in "$@"; do labels+=("apps.maintenance.tests.test_$part"); done
  verify_gap_db && "$PY" manage.py test --settings=config.settings "${labels[@]}"
}
verify_gap_db
```

3. 任务 7 用专项目标，任务 8 和审查修复后跑以下全量。两库系统检查零问题、无迁移漂移、发现总数相同、零失败。记录实际通过与跳过数，逐项核对跳过限于后端差异。既有预检和工单也须通过。

```sh
"$PY" manage.py check --settings=config.test_settings &&
"$PY" manage.py makemigrations --check --dry-run --settings=config.test_settings && gap_tests &&
verify_gap_db && "$PY" manage.py check --settings=config.settings &&
"$PY" manage.py makemigrations --check --dry-run --settings=config.settings && pg_gap
```

4. 成败均单独关闭本次私有实例，核对 PID 文件及套接字消失。

```sh
"$PG_BIN/pg_ctl" -D "$DB_HOST/data" -m fast -w stop &&
test ! -f "$DB_HOST/data/postmaster.pid" && test ! -S "$DB_HOST/.s.PGSQL.$DB_PORT"
```

</details>

### Task 1: 在一次整稿检查中保留本稿事实（G01、G04、G05、G11）

**Files:** 修改 `asset_plan_readiness.py`，新增 `tests/test_activation_facts.py`。

**Interfaces:** 沿用 `_read_once(asset_id: UUID) -> ReadinessReport`。新增 `_read_facts(asset_id: UUID) -> DraftFacts`，字段为 `report: ReadinessReport`、`plan_id: int | None`、`version_id: int | None`、`last: tuple[Change, ...]` 和 `exemption: ExemptionResult | None`，仅内部使用。

- [x] 1. 先用 `applicable(self.m)` 读取未填行，再 `maintain()` 和 `maintain(C(self.m, "clear", {}), number=1)`。另用 `ExemptionFixture.write()` 后重申排除，及 `test_readiness_integrity` 的错挂复核、无稿和新稿情形。

```python
def test_clear_keeps_origin(self):  # F1
    assert (before.last, after.last[0].action, after.last[0].number) == ((), "clear", 2)
    assert dict(after.report.rows[0].values)["frequency"] == "weekly"
    assert (after.plan_id, after.version_id) == (self.version.plan_id, self.version.pk)
    assert after.report == read_plan_readiness(self.asset.pk)

def test_reasserted_exclusion(self):
    assert f.exemption.current is None and f.exemption.latest.reference == "X-17"
    assert f.exemption.latest.excluded[0].plan_item_id == self.m

def test_latest_draft_only(self):
    assert (empty.version_id, empty.report.state) == (None, "draft_required")
    assert (new.report.draft_number, new.last) == (2, ())
    assert (bad.report.rows, bad.last, bad.exemption) == ((), (), None)
```

- [x] 2. 运行 `gap_tests activation_facts`，确认缺少 `_read_facts`。
- [x] 3. 把原 `_read_once` 取证体移入 `_read_facts`，保留 `read_evidence` 采集和既有诊断。从同次 `triggers.items`、`inspections.items` 按报告行序取可信适用行的 `last`，保留 `_assess` 的结果。无稿及整稿失信仅保留能核实的头部。原函数只取 `.report`，不再查一次或加载前稿。
- [x] 4. 运行 `gap_tests activation_facts asset_plan_readiness inspection_readiness readiness_integrity readiness_consistency simulation_snapshot`，新旧断言均通过，原公开结果无新增字段。
- [x] 5. 提交 `gap_commit "Retain verified draft facts during readiness reads" asset_plan_readiness.py tests/test_activation_facts.py`。

### Task 2: 逐项解释缺字段和八类外部待核（G02、G03、G05、G06）

**Files:** 新增 `activation_items.py`、`tests/test_activation_items.py`。

**Interfaces:** `item_gaps(row: ReadinessRow, action: str | None) -> tuple[Gap, ...]`，动作来自任务 1 同明细的 `Change.action`。`Gap` 含 `position, item_id, task_id, description, role, rule, source, review_number, batch, kind, code, field, values, status, missing, why, next_step, materials`。设备项的明细属性留空。`values` 为可信键值对，`missing` 为所缺凭证或字段名元组。

- [x] 1. 维护行只存 `first_due=FIRST, basis="手册"`，补 `TIME` 后重读，另测清空和重确认。再用 `ready()` 及 `expanded()` 的 Other 行，按设计第 4 节用 `assess` 或 `assess_inspection` 产生输入。预期清单手写，勿由被测映射生成。

```python
def test_calendar_missing_then_filled(self):
    assert [(g.code, g.field) for g in before] == [("missing", "calendar"), ("calendar", "calendar")]
    assert before[1].status == "未填" and dict(after[0].values)["calendar"] == "C1"
    assert len(after) == 1 and "覆盖期" in after[0].materials

def test_shift_and_nested_rules(self):
    assert shift == ("calendar", "schedule", "overnight")
    assert (unset, maker, signal) == ((), ("document",), ("document", "signal"))
    assert maker_calendar == ("document", "calendar")
    assert nested == ("document", *shift) and other_missing == ("rule",)
    assert all(g.why and g.next_step and g.materials for g in external)

def test_runtime_and_dual(self):
    assert runtime == ("mes_mapping", "freshness", "counter_reset")
    assert dual == ("calendar", *runtime)
    assert "baseline" not in zero and "baseline" in absent
    assert dual_missing == ("unit", "threshold", "baseline", "sampled_at", "source")
    assert invalid_inspection == ("无法核实", "无法核实")

def test_reconfirm_and_exclusion(self):
    assert codes == ("reconfirm", "missing", "calendar")
    assert all(g.status == "待重确认" for g in reconfirm) and excluded == ()
```

- [x] 2. 运行 `gap_tests activation_items`，确认缺少 `item_gaps`。
- [x] 3. 在 `activation_items.py` 按判断、重确认、`row.missing`、`row.external` 排序。用 `judgment/reconfirm/missing` 和原八类代码分别标识内部、外部。待判断只列决定与说明，排除不复活参数。F1 将清空动作和引用未填分开。重确认保留原值、最新判断和待核标记。用 `InspectionEntry._writer` 写入非法运行量或双触发，沿用现有 `unverified` 诊断，只给核查提示。
- [x] 4. 逐字段覆盖 `rule` 与 `trigger_rules.FIELDS`，按设计第 4 节写中文资料和阻断原因。日历要求版本、时区、覆盖期和特殊工作日，排班要求班表与起止，跨夜要求工厂日归属或不跨日依据。信号说明映射、判断与复位，厂家说明机型、版本和页码。运行量分别说明错表、时效和归零衔接。厂家仅展开已选分支，双触发一侧已齐仍列另一侧。保留零、原始精度及时区。
- [x] 5. 运行 `gap_tests activation_items trigger_rules inspection_rules readiness_gaps`，确认通过，检查所有类别都有具体文案，无默认凭证或时效阈值。
- [x] 6. 提交 `gap_commit "Explain item evidence gaps and external checks" activation_items.py tests/test_activation_items.py`。

### Task 3: 生成本稿结论、豁免待办和可信计数（G01、G03–G05、G10、G11）

**Files:** 新增 `activation_current.py`、`tests/test_activation_current.py`。

**Interfaces:** `assess_current(facts: DraftFacts) -> Current` 使用 `item_gaps`。`Current` 含 `header`（设备、计划及稿 ID、稿号、目录及批准轮次、模板、复核、维护批、点检批、豁免号）、`rows, exemption` 及 `state, gaps, counts, coverage, problems, replacements, reference`。`counts` 为内部、外部、涉及项目三项可空整数。`reference` 为仅供原稿参考的事实和待核项。

- [x] 1. 用 `make_asset("B")`、双方排除后 `exempt()`、仅点检、重申排除、撤回、恢复适用构造各状态。按 `test_readiness_exemptions` 走真实存储，矛盾用 `replace` 构造“当前豁免与适用维护同时存在”的纯函数输入。

```python
def test_draft_and_exemption(self):
    assert (empty.state, empty.gaps[0].code, empty.counts) == ("尚未建稿", "create_draft", (1, None, None))
    assert (both.state, both.counts) == ("本稿未发现资料缺口", (0, 0, 0))
    assert actions == [("record",), ("reconfirm",), ("record",), ()]
    assert operator_only.exemption.action == "record" and waiting.exemption.action is None
    assert restored.exemption.state == "obsolete" and conflict.state == "无法核实"

def test_order_and_counts(self):
    assert one.counts == (1, 1, 1) and filled.counts == (0, 1, 1)
    assert ordered == [(1, "reconfirm"), (1, "missing"), (1, "calendar"),
                       (2, "judgment"), (4, "missing")]
    assert mixed.counts == (4, 1, 3)

def test_isolate_damage_and_replacement(self):  # F4
    assert [draft.state, pending.state, rejected.state] == ["外部依据待核"] * 3
    assert (partial.coverage, partial.counts) == ("仅统计已核实部分", (0, 3, 1))
    assert (bad_inspection.counts, bad_exemption.exemption.state) == ((0, 1, 1), "damaged")
    assert (shared.gaps, shared.counts) == ((), (None, None, None))
    assert (broken.state, len(broken.replacements), broken.gaps) == ("无法核实", 1, ())
    assert stale.state == "须重选" and stale.reference and stale.counts == shared.counts
```

- [x] 2. 运行 `gap_tests activation_current`，确认缺少 `assess_current`。混合行使用周维护待重确认且缺日历、点检待判断、已排除维护、Other 未选规则。`ready()` 后分别破坏维护、点检、豁免计数，共用复核错挂或清空稿内行。对照草稿、待审、驳回和正式替代。
- [x] 3. 在 `activation_current.py` 先处理无稿，其余严格按“无法核实、须重选、仍需补录、外部依据待核、本稿未发现资料缺口”取首个命中。保留位置、异常代码、人工核查动作。按模板及选定版本合并重选并指向受影响行，停止全稿原位补录。共用证据坏则隐藏两侧，局部坏仅统计可信部分，整类未知留空。
- [x] 4. 设备级先列。维护有适用或待判断时不催豁免。应豁免时合并为一次记录或重确认，列理由、依据、覆盖排除及最近可信记录，区分撤回、过时和损坏。点检独立。内部按明细、动作、字段去重，外部按明细、类别去重，涉及数取两者明细并集。异常、来源、重选、历史与正式条件均不计数。
- [x] 5. 运行 `gap_tests activation_current activation_items readiness_exemptions readiness_integrity inspection_readiness`，确认通过且无稿、全排除、局部损坏、整体失信各自数量正确。
- [x] 6. 提交 `gap_commit "Assess current draft gaps with scoped counts and exemption evidence" activation_current.py tests/test_activation_current.py`。

### Task 4: 只从可信链末轮取模拟记录（G01、G07、G10、G12）

**Files:** 新增 `activation_baseline.py`、`tests/test_activation_baseline.py`，修改 `simulation_history.py` 提取共用来源核验。

**Interfaces:** `read_baseline(asset_id: UUID) -> Baseline` 仅内部调用。`Baseline` 含 `summary: RoundSummary | None, snapshot: Snapshot | None, templates: tuple[tuple[UUID, int, int | None], ...], state: str, source: str, notice: str`。复用 `read_chain(asset_id)`、`_summary(row, problems)`、`template_versions(snapshot)`。

- [x] 1. `ready()` 后逐步用 `seed_round` 构造独立情形，末轮分别待审、退回、核对完成。参照 `test_simulation_history` 破坏轮次计数、决定归属、末轮载荷或原配置。两设备都建第 1 轮，再错挂含专属说明的决定。

```python
def test_latest_round_only(self):
    assert states == ["未模拟送审", "待审", "退回", "模拟核对完成"]
    assert pending.notice == "待审锁定，暂不能编辑"
    assert (last.summary.key.number, last.summary.note) == (2, "请修订")

def test_three_damage_levels(self):
    assert all(b.state == "最近轮次无法核实" and b.summary is None for b in disputed)
    assert "他机专属" not in repr(disputed)
    assert corrupt.summary.state == "pending" and corrupt.snapshot is None
    assert lost.snapshot == original and lost.source == "历史来源无法核实"
    assert (self.key, 1, 2) in removed.templates
```

- [x] 2. 运行 `gap_tests activation_baseline`，确认缺少 `read_baseline`。
- [x] 3. 只对 `chain.latest` 解码，链异常时提示停写和人工核查。快照坏时仅保留可信头、决定和锁定提示。将历史查询中 `_matches` 及其 `ValidationError` 处理提取为 `_source_verified(version: AssetPlanVersion, snapshot: Snapshot) -> bool`（从 `models` 导入版本类型），保留原入口措辞，失败仍可读冻结值。查询原模板现行版，勿调用会重读本稿的 `detail_once`。
- [x] 4. 运行 `gap_tests activation_baseline simulation_chain simulation_history simulation_decisions`，确认通过，含缺失末轮不退选、历史来源失败不清空快照。
- [x] 5. 提交 `gap_commit "Separate latest submission trust from current draft evidence" activation_baseline.py simulation_history.py tests/test_activation_baseline.py`。

### Task 5: 对照业务字段、步骤和豁免（G04、G08、G09、G12）

**Files:** 新增 `activation_fields.py`、`tests/test_activation_fields.py`。

**Interfaces:** `compare_fields(facts: DraftFacts, baseline: Baseline) -> Business` 返回 `changes, statuses, impacts, complete, issues`。每项差异 `Delta(key, path, label, old, new, comparable)`，两侧均为 `Cell(value, status)`。项目增删时附存在侧的可信内容。

- [x] 1. 对 `ready()` 的冻结行及本稿行用 `dataclasses.replace` 构造有序对，含重排、重名、冲突、跨设备和待判断。数值用 `Decimal`，用 `12.500` 和 `12.5` 断言精度，另测每班改日历。相同当地时刻与偏移分别用 `Asia/Shanghai` 和 `Asia/Taipei` 的 2020 年时间。检查下列投影。

```python
def test_keys_steps_and_missing(self):  # F3
    assert pairs == [(" M01 ", "m01"), (None, "1"), ("01", None)]
    assert {"steps[1].standard", "steps[2].action", "steps[2].pass_criteria"} <= set(paths)
    assert {"description_cn", "responsible", "cadence", "acceptance", "steps[1].result_requirement"} <= set(paths)
    assert added.old.status == "无对应项" and pending.new.status == "待判断"
    assert not collision.complete and not foreign.changes

def test_meaning_and_precision(self):
    assert equal_decimals.changes == () and zone_paths == ("first_due",)
    assert displayed == ("12.500", "12.5") and old_impacts == ("schedule", "overnight")
    assert threshold.comparable is False and (old_unit, new_unit) == ("hours", "starts")
    assert (old_zero, new_missing.status) == (Decimal("0.00"), "未填")
    assert lost.new.status == "来源损坏" and excluded.new.status == "不适用"

def test_exemption_scope(self):
    assert exemption_paths == ("exemption.reason", "exemption.reference", "exemption.excluded")
    assert (old_keys, new_keys) == (("m01",), ("m01", "m02"))
```

- [x] 2. 运行 `gap_tests activation_fields`，确认缺少 `compare_fields`。
- [x] 3. 在 `activation_fields.py` 先核设备 UUID，按 `checklist_catalog.task_key` 匹配，保留原编号。行匹配冲突或身份不符时仅报无法核实，不泄露对方内容。当前顺序后接仅旧项目。两侧清单完整才判增删，冲突不猜配。按稳定路径逐列对照 `description_cn, responsible, cadence, acceptance`，步骤按原序号及 `action, standard, pass_criteria, result_requirement`，再看判断、说明、规则与实际参数。豁免单列，排除明细 ID 分别映回任务键后按集合比较。
- [x] 4. 用 `trigger_rules.encode(values, compare=True)` 比值，原值保留精度，时间含本地值、偏移和时区键。责任、规则、底层分支或单位变化时标记失去共同含义的字段，其余照比。分开列清空、缺值、判断与重确认状态及外部增减。快照完整但来源损坏仍给可信差异。无历史不生成差异。
- [x] 5. 运行 `gap_tests activation_fields trigger_rules simulation_preparation`，确认通过。另验换版后步骤删除、判定及结果要求改变、单位变更不比较读数大小、仅步骤重排可见。
- [x] 6. 提交 `gap_commit "Compare plan fields by task identity and business meaning" activation_fields.py tests/test_activation_fields.py`。

### Task 6: 分开解释业务变化、来源变化与正式条件（G07–G12）

**Files:** 新增 `activation_comparison.py`、`tests/test_activation_comparison.py`。

**Interfaces:** `build_report(facts: DraftFacts, baseline: Baseline) -> GapReport` 组合 `assess_current` 和 `compare_fields`。`GapReport(current, simulation, comparison, formal, scope)` 中 `comparison` 含 `extent, message, business, provenance`，`simulation` 仅投影轮号、稿号、状态、时间、决定、说明、编辑提示及可信冻结事实，剔除 `RoundKey` 和写入凭据。

- [x] 1. 参照 `test_simulation_preparation.PreparationTests.test_reconfirm_same_value` 退回后重申同文并重确认同值。另用 `add_other()` 让两条点检均适用，第 2 批只改后一行。构造同号批次的新稿、改设备号和名称、换目录、换版未判断、待审换版及共用复核损坏。另存可信新稿后只破坏旧稿 `InspectionBatch.change_reason`，分别比较等值和异值。

```python
def test_scope_and_history(self):
    assert extents == ("无历史", "完整", "部分可比", "无法对照")
    assert damaged.message == "部分可比，历史来源无法核实"
    assert not damaged.business.changes and "无业务字段变化" not in repr(damaged)
    assert changed.business.changes and live_before == live_after
    assert not any(d.path == "removed" for d in broken.business.changes)

def test_actual_sources(self):  # F2、F3
    assert (first_batch, second_batch, head) == (1, 2, 2)
    assert {"asset_code", "name", "catalog_id", "round_no", "template_id", "draft_number"} <= set(source_paths)
    assert (origin_before, origin_after, status) == (1, 2, "待重确认")
    assert same.message == "无业务字段变化" and same.provenance
    assert (old_owner, new_owner) == ((2, "operator", 1), (3, "operator", 1))

def test_edit_notice(self):
    assert "有理由退回" in pending.simulation.notice
    assert pending.current.state == "须重选" and pending.current.gaps == ()
    assert "未批准、未生效、不可派工" in pending.scope
```

- [x] 2. 运行 `gap_tests activation_comparison`，确认缺少 `build_report`。
- [x] 3. 实现四种范围。可信空链为无历史，链或快照不可信时无法对照。只有两侧可信、完整可比且业务字段相同才写“无业务字段变化”。仅重申同值且待重确认时独立标明状态。有可信差异仍显示，历史来源坏按审定提示，当前稿独立评估。锁定、须先退回和不可原样重送不计资料缺口，不调用送审准备来代替比较。
- [x] 4. 来源单列设备显示信息、计划及稿、目录 UUID 和批准轮次、模板选定版和现行版、复核、维护批、点检批、豁免号。行来源取 `item.origin.number`、`last_number` 与冻结行 `judgment.origin.number`、`config.number`，附稿和责任。显示名、操作人、时间、流水、整批原因和行序不算业务变化。始终列批准人身份授权、正式决定及审计、现行版并发替换和未结任务占用尚未核验。
- [x] 5. 运行 `gap_tests activation_comparison activation_fields activation_baseline simulation_preparation`，确认通过，尤其检查等值历史损坏与单纯来源变化。
- [x] 6. 提交 `gap_commit "Report comparison scope and actual row provenance separately" activation_comparison.py tests/test_activation_comparison.py`。

### Task 7: 保证本稿、末轮和两侧模板属于同一读取时点（G10、G13）

**Files:** 新增 `activation_consistency.py`、`tests/test_activation_consistency.py`、`tests/test_activation_races.py`。

**Interfaces:** `_read_once(asset_id: UUID) -> tuple[DraftFacts, Baseline]` 在保护内依次调用 `_read_facts`、`read_baseline`。`consistent_gaps(asset_id: UUID) -> GapReport` 用 `build_report` 组装。复用 `simulation_consistency` 的事务边界和原始坐标，保持模拟查询接口不变。

- [x] 1. 依照 `test_simulation_read_races.CoordinateTests` 在中间取证时用保存点改值再撤销。逐一覆盖隐藏的计数行、末条、目录轮次、共用复核、决定、原模板以及仅将末轮 `payload` 改为 `{}`。另测每次都变和稳定损坏。照 `test_simulation_service.ManualTests` 检查调用者未提交的改名、隔离级别及回滚。

```python
def test_transient_evidence(self):  # F5
    assert observed == stable and attempts == 2
    assert churn_attempts == 2 and error.code == "activation_gaps_changed"
    assert persistent_attempts == 1 and persistent.comparison.extent == "无法对照"

def test_manual_transaction(self):
    assert original == restored and mode_after == mode_before and not autocommit_during
    assert seen_name == "临时值" and select_in_transaction and all(select_in_transaction)

def test_standalone_postgres(self):
    assert (isolation, read_only) == ("repeatable read", "on")

def test_concurrent_reads(self):
    assert before != fresh and during in (before, fresh)
    assert during == (fresh if outer else before)
```

- [x] 2. 使用 `test_simulation_read_races.interleave(read, write, needle)` 让另一连接分别提交配置、换稿、送审、决定和当前已移除的原模板换版。独立、外层及手工事务都要在读取相关旧值后放行写入。运行 `gap_tests activation_consistency` 和上文“隔离库命令”第 1、2 步准备的 `pg_gap activation_consistency activation_races`。确认缺少 `consistent_gaps`，真实竞争用例在 PostgreSQL 被选中。
- [x] 3. 在 `activation_consistency.py` 对 SQLite 和独立 PostgreSQL 使用 `simulation_consistency.consistent_read` 的事务路径，传 `number=None` 和组装结果的零参数回调，后者实测 `REPEATABLE READ, READ ONLY`。已有 PostgreSQL 事务或关闭自动提交时进入专用 `_checked_gaps(asset_id: UUID) -> GapReport`。不提交、不回滚或改变调用者隔离级别。
- [x] 4. 每次在同一保护内重新确定末轮。用 `readiness_consistency._coordinates`、`simulation_consistency._sequences`、`_chain` 和 `read_evidence.collect()` 校验前、中、后。中间只认实际参与结果的稿、目录批准、复核、三侧计数行 ID 与末条、完整轮次链与决定、末轮载荷及核验结果（从 `collect` 的实际轮次行保留，不能仅取 `_chain` 中的 `digest`）、当前及原模板现行版。包括空链、异常隐藏量和已移除模板。不能只比较前后摘要或沿用 `number=None` 的空模板集合。首次不一致整次重读，第二次抛 `ValidationError(code="activation_gaps_changed")` 提示刷新。
- [x] 5. 运行 `gap_tests activation_consistency simulation_read_races` 和 `pg_gap activation_consistency activation_races simulation_read_races`，确认适用用例通过，真实并发无跳过且无悬挂连接。按隔离库命令第 4 步停库。
- [x] 6. 提交 `gap_commit "Read gaps and the latest submission at one consistent point" activation_consistency.py tests/test_activation_consistency.py tests/test_activation_races.py`。

### Task 8: 公开只读入口并跑通 P-100（G01–G14）

**Files:** 新增 `asset_plan_activation_gaps.py`、`tests/test_activation_service.py`。修改 `tests/test_simulation_service.py` 和 `tests/simulation_fixtures.py` 提取合成 P-100 场景，保留原断言。

**Interfaces:** 只开放 `read_plan_activation_gaps(asset_id: UUID) -> GapReport` 和 `GapReport` 类型。查询委托任务 7 的 `consistent_gaps`。

- [x] 1. 将 `ExampleTests.catalog` 与 `test_example` 至第 2 轮核对完成的安排提取为 `P100Fixture(SimulationFixture)` 的 `catalog` 和 `checked_p100(self)`，返回原例用到的送审准备、首轮收据、退回和完成收据。沿用原服务。查后以 `number=5, review=5, expected_round=2` 保存 `C(self.o, "save", dict(SHIFT, basis="点检3", shift_basis="交接后"))`，第 6 批后改回班末。

```python
def test_p100(self):
    assert header == ("P-100", 3, 5, 2, 5, 0, 2, "模拟核对完成")
    assert (r.current.state, r.current.counts) == ("外部依据待核", (0, 4, 2))
    assert [(g.task_id, g.code) for g in r.current.gaps] == [
        ("M01", "calendar"), ("O01", "calendar"), ("O01", "schedule"), ("O01", "overnight")]
    assert references == ["C1", "C1"] and shift == ("A", "班末")
    assert allowed_before and "simulation_unchanged" in blockers_after_restore
    assert diff == [("o01", "shift_basis", "班末", "交接后")] and batches == (5, 6)
    assert revised.current.counts == (0, 4, 2) and restored.comparison.message == "无业务字段变化"

def test_read_only(self):
    assert unknown.code == "asset_not_found" and rows_before == rows_after
    assert empty.comparison.extent == "无历史" and not empty.comparison.business.changes
    assert first == second and not (keys & {"approved", "executable", "can_activate", "expected", "edit_round"})
    locks = ("FOR UPDATE", "FOR NO KEY UPDATE", "FOR SHARE", "FOR KEY SHARE")
    assert business_sql and all(sql.startswith("SELECT ") and not any(k in sql for k in locks) for sql in business_sql)
    with self.assertNumQueries(0):
        assert asdict(first) == asdict(second)
```

- [x] 2. 对无稿、未送审全排除、待审、退回、核对完成、须重选、单侧损坏和链异常各重复查询。用 `CaptureQueriesContext` 只排除事务控制语句，拒绝任何行锁、写入和 DDL。递归检查冻结对象、无 ORM 引用及放行凭据，核对计数、记录、决定和工单不变。额外传 `draft_number, snapshot, verified, proof` 分别报 `TypeError`。运行 `gap_tests activation_service`，确认新入口缺失。
- [x] 3. 在 `asset_plan_activation_gaps.py` 实现上述单参数入口。没有其他动作。对照 `prepare_plan_review` 确认外部四项仍允许模拟送审，待审不解锁，同值恢复不允许原样重送。测多行时不逐行查库，只解码所需末轮。
- [x] 4. 运行 `gap_tests activation_service simulation_service simulation_edits simulation_history`，确认通过。按上文隔离库命令第 1–4 步执行双库全量，检查 G01–G14 和 F1–F5。
- [x] 5. 提交 `gap_commit "Expose read-only activation gaps and verify P-100" asset_plan_activation_gaps.py tests/test_activation_service.py tests/test_simulation_service.py tests/simulation_fixtures.py`。

#### 整分支独立审查与交接

请未参与实现的审查者按设计、验收索引和五项风险检查 `8def70d..HEAD` 整个分支，重点核对历史失信、跨设备泄露、瞬变与伪放行。每个有效问题先复现红灯、修复、复测、单独提交，再重跑双库并复审。将结果、跳过原因、剩余边界和下一步写回 `STATUS.md` 与本计划，运行 `./scripts/codex-check`、`git diff --check`，仅提交这两份记录。以 `git diff --check 8def70d HEAD` 无输出及 `git status --short --branch` 工作树干净结束，交用户验收。

## 2026-12-21 实施与验收记录

用户批准计划提交 `0232986`，选择当前会话逐项 TDD。开发在 `codex/task12-phase-sixteen` 完成，基准为 `main@8def70d`。每项先运行新增测试并确认预期失败，随后实现，复跑专项后单独提交。表中数量为各次运行，部分既有用例重叠。

| 任务 | 提交 | 专项验证 |
| --- | --- | --- |
| 1 本稿事实 | `fa0b56e` | SQLite 50 通过，区分清空与从未填写，旧接口无变化 |
| 2 逐项缺口 | `4947723` | SQLite 35 通过，八类待核按适用规则展开 |
| 3 设备结论 | `e9f5579` | SQLite 45 通过，唯一应核豁免损坏时内部数量留空 |
| 4 末轮基线 | `7f10c88` | SQLite 30 通过，不回退，不显示他机决定 |
| 5 业务对照 | `b8654d8` | SQLite 27 通过，覆盖任务键、步骤、单位、时区和精度 |
| 6 来源与范围 | `d2feb8e` | SQLite 28 通过，设备不匹配时整段历史均隐藏 |
| 7 同一时点 | `a732cd1` | SQLite 14 通过、11 跳过，PostgreSQL 40 通过，含 15 项新增多连接竞争 |
| 8 入口与 P-100 | `0de502a` | SQLite 21 通过，内部 0、外部 4、涉及 2 项，班次依据修订独立展示 |

第 7 项有一处实施调整。复核失效时，公开报告隐藏目录批准轮次、复核号和现行模板版本。三种先改后恢复的情形都曾漏掉一次重读。为保留实际观察值，在 `asset_plan_history.py`、`asset_plan_readiness.py` 和 `read_evidence.py` 增加内部采集，原接口及数据库结构不变。采集不全会漏掉变化，误判则会多提示刷新。

首轮全量两库各 1,149 项。SQLite 1,009 通过、140 项 PostgreSQL 专项跳过。PostgreSQL 16 有 1,148 项通过，仅跳过 SQLite 专属的导入数据库类型校验。新增 64 项在 PostgreSQL 全部通过，其中 SQLite 通过 48、跳过 16。两库系统检查无问题、无迁移漂移。

### 独立审查与整改

独立审查者通读 `8def70d..0de502a` 的 26 个变更文件及相关既有代码，在隔离内存库复现 2 项重要问题、1 项较小问题。无严重问题，无搁置判断。第三项会使 G09 的字段对照遗漏必须补齐的资料，按影响验收的缺陷处理。三个问题各自先写失败测试、修复、复跑专项并独立提交。

| 提交 | 复现和修复 | 专项结果 |
| --- | --- | --- |
| `d38bb1b` | 共用复核损坏时保留独立核实的目录、模板原版和现行版、受影响位置及待审退回指引。判断、配置和总量继续隐藏。勾选稿也损坏时禁止恢复来源 | 46 通过，1 项 PostgreSQL 专项跳过 |
| `199ee75` | 厂家文件 D1 已填但缺配套字段时显示“部分已填，待核”。覆盖每班、信号和运行量，保留待重确认标记 | 22 通过 |
| `78a9aac` | 每班切至厂家规则后，型号、版本、页码、底层规则在对照区逐一从“不适用”变为“未填”，标为不可比 | 27 通过 |

独立审查覆盖八项实现。执行者另行复核了 `0de502a..78a9aac` 修复差异及回归结果。

### 最终双库验收

以 `78a9aac` 为功能验收提交，SQLite 内存库和新建的私有 PostgreSQL 16 实例均只使用合成资料。G01–G14 和 F1–F5 的对应测试全部通过。系统检查均为零问题，迁移检查均无变更，未改模型、迁移、生产依赖或工单流程。

| 后端 | 发现 | 通过 | 跳过 | 失败 | 其中本阶段新增 |
| --- | ---: | ---: | ---: | ---: | --- |
| SQLite | 1,153 | 1,013 | 140 | 0 | 52 通过，16 项 PostgreSQL 专项跳过 |
| PostgreSQL 16 | 1,153 | 1,152 | 1 | 0 | 68 全部通过，含新增的 4 个审查回归用例 |

逐项核对跳过记录。SQLite 跳过 3 项并发覆盖、14 项并发、61 项并发提交、1 项约束标识、56 项行锁、1 项快照设置、4 项事务覆盖。PostgreSQL 只跳过 `test_apply_rejects_sqlite_without_bypassing_vendor_guard`。所有本次临时数据库实例均已停止并确认套接字和 PID 文件消失。

只读入口为 [read_plan_activation_gaps](../../../apps/maintenance/asset_plan_activation_gaps.py)。本次仅在本地分支验收，未发布。正式审批、权限、审计、生效互斥和派工仍未开放。工厂日历、班表、厂家文件、信号及 MES 均未接入验真。现有证据核对不承担对特权同步篡改的独立审计。下一步由用户决定分支集成方式。
