# Task 12 第二十阶段 · 候选设备状态信号清单只读预检 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 工程师用一版有序清单核对一台设备最新稿的状态信号、任务归属和规则原文，能追到每条依据、并存问题和补正建议，所有正式缺口保持原值。

**Architecture:** 方案 A 在内存中固定并检查整份候选，再调用一次 `read_plan_activation_gaps`。仅从同一份 `GapReport` 选择可信明细、核对和汇总，将原报告完整附回。沿用现有事务和重读机制，信号层不另查台账。

**Tech Stack:** 仓库现有 Python 3.12、Django 5.2 LTS、冻结数据类、Django 测试框架、内存 SQLite、隔离 PostgreSQL 16。

**Spec:** [第二十阶段正式设计](../specs/2026-12-21-candidate-equipment-signals-preflight-design.md) 的 `69ba39d` 全文和全部补充细则已经用户批准，见 `96d2ed1`。执行者须同时阅读设计与本计划。用户已批准 `48ad779`，选择方案 A 逐项实施和独立审查。执行结果见[实施与验收记录](#实施与验收记录)。

## Global Constraints

- 一次只接收一台当前设备 UUID 和一版候选清单。仅内部只读，不上传、不持久化、不绑定、不代选、不消项，不改台账、模板、计划、锁定、送审或历史。
- 不接现场、MES 或网络，不读取链接、不执行公式或条件，不生成任务、通知、工单或授权。不新增表、迁移、生产依赖、页面、外部 API 或正式权限流程。
- 输入位置从 1 开始。仅设备编号用 `normalize_asset_code`，Task ID 用 `task_key`。信号名称、来源、触发条件、复位依据仅去首尾空白，其余逐字匹配。
- 同行联合定位，同一信号允许多任务。冲突按可信字段独立认定，整套相符必须有同一完整行。缺省、无效和明确 Task ID 分列，未标行不能自动分配。
- 保留设计第 6 节 的 5／10／13 个顺位及中文结论。四类项目依次是明确相符、归属未明确、待澄清、未试核。未知、不适用和可信零分开。
- 每次固定一次候选、读取一次完整缺口，已有 PostgreSQL 校验最多两次业务尝试。保持 `asset_not_found`、`activation_gaps_changed`、旧查询与第 1 版快照契约。不得引入专项台账读取、写锁、延迟访问或额外重试。
- 合成夹具和隔离测试库专用。原工作区、业务库、远端与既有服务保持不动。正式待核、批准、生效及派工条件原样保留，现场真实性仍须另核。

## Review Focus

- R1 同一行对象在两个位置出现且含会抛错的对象。只记录安全类型和两个位置，不触发自定义转换或复制。见 T1 `test_alias_and_hostile_value`。
- R2 相同规则有两份可核实出处和一份损坏出处。仍能辨认已有副本，坏出处单列待核。见 T2 `test_mixed_origins`。
- R3 所有定位字段均不可读，但 Task ID 明确为 O01。只对不能排除的项目提示。见 T3 `test_blind_row_with_owner`。
- R4 同一完整未标行对不同任务一项相符、一项有差异。两项都保留该行，换计划顺序不变。见 T5 `test_reuse_without_consumption`。
- R5 已有事务内写过临时名称，读取失败。调用者仍能观察自己的临时值并自行回滚。见 T7 `test_failure_keeps_caller_transaction`。

---

## 文件、顺序和执行约定

路径相对 [apps/maintenance/](../../../apps/maintenance/)。均为拟新增文件。测试列省略 `tests/`。T1–T3 检查清单，T4 独立选择计划范围，T5–T6 合并证据，T7 暴露入口，T8–T9 用真实事务验证该入口。没有新增通用读取层。

| 任务 | 文件及责任 | 测试与夹具 |
|---|---|---|
| T1 | `signal_input.py` 固定、校验与保留原值 | `signal_fixtures.py`、`test_signal_input.py` |
| T2 | `signal_catalog.py` 全表证据、分组和前两层计数 | `test_signal_catalog.py` |
| T3 | `signal_lookup.py` 精确、近似和潜在影响的行集 | `test_signal_lookup.py` |
| T4 | `signal_items.py` 当前适用范围与正式依赖 | `signal_plan_fixtures.py`、`test_signal_items.py` |
| T5 | `signal_compare.py` 单项三层核对和主因 | `test_signal_compare.py` |
| T6 | `signal_report.py` 问题索引、四层对账和整体结论 | `test_signal_report.py` |
| T7 | `asset_plan_signals.py` 只读入口、事务所有权和兼容性 | `test_asset_plan_signals.py`、`test_signal_transactions.py` |
| T8 | 只新增单次提交的并发验收 | `signal_race_fixtures.py`、`test_signal_races.py` |
| T9 | 只新增重读、读点一致性及输入隔离验收 | `test_signal_evidence.py` |

执行时在 `/Users/louiswang/.codex/worktrees/task12-phase-twenty/TPM` 核对 `codex/task12-phase-twenty`、干净起点和批准的计划提交。先读 [AGENTS.md](../../../AGENTS.md)、[CONTEXT.md](../../../CONTEXT.md)、[STATUS.md](../../../STATUS.md)、[Task 12 待办](2026-11-30-equipment-maintenance-backlog.md)。用同一 zsh 终端定义下列命令。`p20_tests` 接受去掉 `test_` 前缀的模块名或 `模块.类.方法`，无参跑全量。`96d2ed1` 现有 11 模块 SQLite 基线为 92 项，91 通过、1 跳过（`test_activation_consistency` 的 PostgreSQL 快照设置），零失败。

```sh
export PY=/Users/louiswang/Maintenance/TPM/.venv/bin/python DEBUG=true PYTHONDONTWRITEBYTECODE=1
p20_tests() {
  local part
  local -a labels
  labels=()
  for part in "$@"; do labels+=("apps.maintenance.tests.test_${part}"); done
  "$PY" manage.py test --settings=config.test_settings -v 2 "${labels[@]}"
}
p20_commit() {
  local message="$1" file
  shift
  local -a files
  files=()
  for file in "$@"; do files+=("apps/maintenance/$file"); done
  git add -- "${files[@]}" && git diff --cached --check -- "${files[@]}" &&
    git commit -m "$message" -- "${files[@]}"
}
git status -sb
./scripts/codex-check && p20_tests trigger_rules inspection_rules activation_items activation_current activation_service activation_consistency simulation_snapshot document_items document_report asset_plan_documents document_transactions
```

**逐例执行。** 每张表中一个编号为一组验收，设计第 8、9 节同号行的全部变体都要跑。按输入变体逐次执行步骤 1–4，每次只加一个行为，用 `subTest` 标明变体或分设方法。表内为测试方法名和核心 Python 断言，局部量由同一行输入和本任务接口取得。独立写出预期原文、位置、计数与代码，不复用被测排序或分组算法推导期望。每组还核对设计中的全部次要证据。下表按验收组定位主测试，跨层要求在后续任务复核。数字顺位均用设计第 6 节对应的列，不比较不同列的数字。每项最后检查 `git diff`、`git status -sb` 和拟提交的新文件，再按路径提交。

用 `SimpleTestCase` 验证内存计算，`TestCase` 验证合成计划，`TransactionTestCase` 验证事务。新模块先在测试方法中用 `find_spec` 或 `hasattr` 断言入口可用，再核查行为。记录可解释的断言失败。导入、夹具、连接错误及跳过均不算红灯。已由既有实现保证的场景首跑即绿记作回归保护，不人为制造失败。下文输出均用冻结数据类、元组和内建不可变标量。`None` 表示无法提供值，状态字段说明原因。

### Task 1: 固定一版输入并保留所有原始位置

**Files:** `signal_input.py`、`tests/signal_fixtures.py`、`tests/test_signal_input.py`。

**Interfaces:**
- Consumes: 本模块定义 `SignalList(ref: str, version: str, source: str, rows: list[SignalRow] | tuple[SignalRow, ...])`、`SignalRow(asset_code: str, signal: str, source: str, condition: str, reset: str, task_id: str | None = None, reference: str | None = None, sheet: str | None = None, number: int | None = None, note: str | None = None)`。输入允许调用后改动。
- Produces: `prepare_signals(candidate: SignalList) -> Prepared`，`clean(value: object) -> str | None`。`Prepared(header: Header, rows: tuple[Row, ...])`。表头与逐行结果保留同名清理值、`raw` 原字段值对、必填项 `valid` 和 `issues`。`Issue(position: int | None, field: str, code: str, reason: str, advice: str)`。行另有 `position, located, asset_key, owner_key, owner_state`，归属状态为 `explicit / omitted / invalid`。

- [x] **Step 1** 在夹具写 `sig01() -> SignalList`，逐字录入设计第 2 节原行 18–24，表头 `SIG-01 / 2 / 设备工程部合成资料`。后文以第 18 行为 M02 基准。先写 `test_envelope`，无清单、非列表或元组的记录集合报 `TypeError`，空序列保留有效表头。三个表头字段各测缺值、空白、NUL 及非文本。调用者在复制结束前保持输入稳定。再逐行写下列用例。

| 编号 | 测试方法 | 输入和检查点 | 关键断言 |
|---|---|---|---|
| SIG03 | `test_bad_row_keeps_all_fields` | 混入字典行、非文本、纯空白、含 NUL 的五个必填值和四个异常辅助字段。原行号重复、0、负数、布尔值分测，公式和链接保留原文。bad 为九处异常行 | `assert len(bad.issues) == 9 and not bad.valid and good.valid` |
| SIG04 | `test_separate_identity_rules` | 设备和任务分别变大小写、首尾空白及 Straße／STRASSE。省略、None、空白、数字、NUL 分测，原值仍可读 | `assert a.asset_key == b.asset_key and a.owner_key == b.owner_key and states == ("omitted","omitted","invalid","invalid","invalid")` |
| SIG05 | `test_literal_fields` | 四字段逐个测首尾空白同值、内部空格、大小写、半全角、零、语言、单位、比较符和时长差异。T1、t1、T01 保留三值 | `assert clean(" T1 ") == "T1" and len(sources) == 3 and clean("温度≥80℃") != clean("温度 >= 80°C") and clean("持续5分钟") != clean("持续300秒")` |
| R1 | `test_alias_and_hostile_value` | 同一记录出现两次，备注对象的转换、求值、复制均抛错。固定后改行并清空列表，仍可安全复制报告 | `assert positions == (1, 2) and calls == [] and names == ("轴承温度", "轴承温度")` |

- [x] **Step 2** 运行 `p20_tests signal_input`。预期准备入口缺失或错误丢失原值、误认空白 Task ID 时红灯。
- [x] **Step 3** 在 `signal_input.py` 实现上列接口。只读取约定字段，内建文本去首尾空白，原始行号仅收正整数且排除布尔值。每个坏行仍占一个位置。选填仅省略或 `None` 算缺省。不可安全保留的值只记字段、位置与安全类型名，不调用自定义方法或遍历嵌套对象。表头缺项留诊断，行的 `valid` 只取五项必填。分别复用 `apps.assets.models.normalize_asset_code`、`checklist_catalog.task_key`。
- [x] **Step 4** 运行 `p20_tests signal_input document_input`，应为 `OK`，空集合、异常行和原文均可独立核查，无数据库访问。
- [x] **Step 5** 提交 `p20_commit "Freeze candidate signal rows and validate literal fields" signal_input.py tests/signal_fixtures.py tests/test_signal_input.py`。

### Task 2: 按可信字段认定整份清单的重复、冲突及歧义

**Files:** `signal_catalog.py`、`tests/test_signal_catalog.py`。

**Interfaces:**
- Consumes: `prepare_signals(candidate: SignalList) -> Prepared`。用 `sig01()` 的单行变体、全表和另一设备的未引用任务。
- Produces: `build_catalog(prepared: Prepared) -> Catalog`。`SignalKey = tuple[str, str, str]` 依次为规范设备号、清理后的来源、名称。`Catalog` 持有 `prepared, groups, duplicates, conflicts, ambiguous, problem_positions, row_counts, group_counts, quality`。`Group` 按 `key, owner_key` 保存全部行、完整规则对及触发和复位各值的原位置。仅合法未标组用 `owner_key=None`。`quality` 为设计第 6 节顺位整数。

- [x] **Step 1** 按原位置核对每个规则组。`group_counts` 只统计身份所需字段均有效的组，不能因复位缺失少计明确任务组。行数元组依次为总行、可定位、无法定位、五项有效、五项异常、Task ID 缺省、Task ID 无效、辅助异常、问题行。组数依次为设备、信号、明确任务组、含未标行的信号、重复组、冲突组、未标歧义信号。

| 编号 | 测试方法 | 输入和检查点 | 关键断言 |
|---|---|---|---|
| SIG07 | `test_shared_signal_distinct_owners` | 只取 18、20，维护和点检分别归组。T5 再验两项相符 | `assert c.group_counts == (1,1,2,0,0,0,0)` |
| SIG08 | `test_duplicates_and_remote_conflict` | 同规则两副本加另一图纸，行号和备注变动。隔行再加相反规则并置换，另测未查询设备冲突。前三行仍同组 | `assert positions == (1,2,3) and len(c.duplicates) == len(c.conflicts) == 1 and reordered.group_counts == c.group_counts` |
| SIG19 | `test_independent_trusted_fields` | 高温报警／人工复位对高温预警／缺失，互换差异字段。控制组为同触发缺复位、缺来源或无效任务。只改可信字段就能确定冲突 | `assert conflicting_fields == ("condition",) and counts == (1,1,0,0,0)` |
| R2 | `test_mixed_origins` | 两份相同资料引用和原表名，第三行原表名损坏。保留完全重复和待核出处 | `assert same == (1,2) and unknown == (3,) and c.group_counts[4] == 1` |
| 补验 | `test_quality_and_counts` | 第 2 节整表。另分别给坏表头兼空表、空表、无效任务、仅重复、仅辅助异常、合法缺省 | `assert c.row_counts == (7,6,1,6,1,1,0,0,5) and c.group_counts == (2,3,3,1,1,1,0) and ranks == (1,2,3,4,4,5)` |

- [x] **Step 2** 运行 `p20_tests signal_catalog`，预期缺少分组，或不完整行丢失可信冲突字段时红灯。
- [x] **Step 3** 在 `signal_catalog.py` 先按身份各自所需字段有效性计数。无效任务仍可定位，不能进入任务组。明确任务按字段收集全部有效原文，有多个值就记录各自位置，双冲突计一组。完整规则按同信号、同归属、同触发和复位归重，出处只比引用及表名。仅至少两套不同的完整未标规则才计歧义。问题位置取行异常、重复、冲突、歧义涉及位置的并集。表头单列。按设计选首个适用质量顺位。
- [x] **Step 4** 运行 `p20_tests signal_input signal_catalog`，应为 `OK`。另核对两条行数等式、非相邻冲突、仅残缺未标行不计完整套数和调序后数量稳定。
- [x] **Step 5** 提交 `p20_commit "Group candidate rules and retain independent field conflicts" signal_catalog.py tests/test_signal_catalog.py`。

### Task 3: 区分精确命中、差异线索和不能排除的行

**Files:** `signal_lookup.py`、`tests/test_signal_lookup.py`。

**Interfaces:**
- Consumes: `build_catalog(prepared: Prepared) -> Catalog`。调用方只传完整 `SignalKey` 和已用 `task_key` 规范的当前任务。
- Produces: `lookup_signals(catalog: Catalog, *, key: SignalKey, owner_key: str) -> Matches`。`Matches` 的 `exact, direct, untagged, other, invalid, near_source, near_name, possible` 均为按输入位置排列的 `tuple[Row, ...]`，`direct / untagged / other / invalid` 四个子集组成全部精确行。`possible` 可含精确但任务无效的行。

- [x] **Step 1** 目标固定为 A／T1／轴承温度／M02，按输入位置核查各集合及各行原值。清单统计与项目潜在影响独立断言。

| 编号 | 测试方法 | 输入和检查点 | 关键断言 |
|---|---|---|---|
| SIG06 | `test_same_row_joint_key` | 依次给 A／T2 同名、A／T1 异名、B／T1 同名，再加原行 18。只取同一行的三项 | `assert not first.exact and source_pos == (1,) and name_pos == (2,) and direct_pos == (4,)` |
| SIG16 | `test_exclude_known_mismatch` | 相符行外另有相反复位且缺来源。补 T1、T2、设备 B 逐次重查。后两者不干扰 | `assert possible_sizes == (1,0,0,0) and direct_sizes == (1,2,1,1)` |
| SIG17 | `test_partial_location_or_bad_task` | 仅缺名称、来源、编号或三项全缺都无法定位。仅 Task ID 空白可定位且仍干扰，不能落入未标 | `assert len(m.exact) == len(m.invalid) == len(m.possible) == 1 and not m.untagged and c.row_counts[6] == 1 and c.group_counts == (1,1,0,0,0,0,0)` |
| R3 | `test_blind_row_with_owner` | 三定位全坏，仅 Task ID 明确 O01。再去掉任务，两个项目都受影响 | `assert affected == (("O01",), ("M02","O01"))` |

- [x] **Step 2** 运行 `p20_tests signal_lookup`，预期跨行拼接、其他设备混入或把无效任务算作合法未标时红灯。
- [x] **Step 3** 在 `signal_lookup.py` 按三元身份精确取行，分四类归属。同设备同名异源和同源异名保留线索。任一可信定位值不同或明确属于别的任务则排除干扰。其余定位不全或任务无效行进入潜在影响。触发、复位的文字不参与排除。三定位皆坏仍保留原位置，供 T6 集中提示。
- [x] **Step 4** 运行 `p20_tests signal_lookup signal_catalog`，应为 `OK`。有准确命中时线索仍可追溯。反向核查只有其他设备时所有项目证据集合均空。
- [x] **Step 5** 提交 `p20_commit "Separate exact signal evidence from hints and uncertain rows" signal_lookup.py tests/test_signal_lookup.py`。

### Task 4: 从同一份当前稿选出可信状态明细

**Files:** `signal_items.py`、`tests/signal_plan_fixtures.py`、`tests/test_signal_items.py`。

**Interfaces:**
- Consumes: `read_plan_activation_gaps(asset_id: UUID) -> GapReport` 的 `current: Current`，见 [activation_current.py](../../../apps/maintenance/activation_current.py)、[activation_items.py](../../../apps/maintenance/activation_items.py)。`clean(value: object) -> str | None` 和 T2 `SignalKey`。
- Produces: `select_signals(current: Current) -> Selection`。`Selection(items: tuple[SignalItem, ...], scope: str, pending: bool, total: int | None)`，范围取 `unknown / reselect / no_draft / partial / known`。`SignalItem` 持有 `gap: Gap, dependencies: tuple[Gap, ...], key: SignalKey | None, owner_key: str, missing: tuple[str, ...], reconfirm: bool, asset_valid: bool`。计划已存原文取 `gap.values`。

- [x] **Step 1** 新建 `SignalPlanFixture(SimulationFixture)`，`signal_draft(self, *, configure: bool = True) -> None` 复现设计第 2 节。沿用 [模拟夹具](../../../apps/maintenance/tests/simulation_fixtures.py)，覆盖 `catalog(self, *rows)`，以 `workbook_bytes` 保留原行，在 `Checklist - Other` 加入 M02、O01、O02、M03，责任依次 Maintenance、Operator、Operator、Maintenance。取 `catalog_a` 的四个条目主键，按 `(0,1,1,0)` 从 `self.draft.items` 复制并替换 `catalog_item_id`，存下 `self.signal_choice = self.publish(draft, *ids)`，再 `self.save(self.signal_choice, expected_number=1)`。取第 2 稿 `self.version`，按位置重取四个主键为 `self.m02, self.o01, self.o02, self.m03`。`configure=False` 停在待判断。否则 `self.applicable` 四项，`maintain` 和 `inspect_save` 各一批 `TriggerChange`，按 18、20、21、22 行独立写原文。前三项 `rule="condition"`，M03 为 `rule="manufacturer", underlying="condition", model="示例", document="D", revision="V", page="1"`。先断言 `current.counts == (0,5,4)` 再测选取。

| 编号 | 测试方法 | 输入和检查点 | 关键断言 |
|---|---|---|---|
| SIG21 | `test_select_verified_external_signals` | 基准四项及 M03 依赖。另测点检厂家状态、排除、日历、每班、维护运行量和双触发。只选状态项 | `assert tasks == ("M02","O01","O02","M03") and codes_m03 == ("document","signal") and s.total == 4` |
| SIG22 | `test_pending_or_known_zero` | 分别取未判断、Other 规则未选、厂家底层未选、仅已知非信号。再混入可信项 | `assert totals == (None,None,None,0) and pending == (True,True,True,False)` |
| SIG25 | `test_latest_or_no_scope` | 无稿、最新稿仅信号字段缺项、最新稿损坏但旧稿齐备、模板待审或驳回、生效替代。后者保留旧依赖仅供参考 | `assert absent.counts == (1,None,None) and scopes == ("no_draft","known","unknown","known","known","reselect") and not replaced.items` |
| SIG26 | `test_partial_trust` | 分开破坏维护、点检计数，豁免与共用复核。配正常和冲突候选在 T6 复测。共用受损不能借历史明细 | `assert maintenance_bad == ("O01","O02") and inspection_bad == ("M02","M03") and exemption_keeps_inspection and not review_bad.items` |
| 补验 | `test_asset_and_reconfirmation` | 编号空白、非文本、NUL 各保留四项但无可查键。重作同项适用性判断，核对重确认标志及旧值 | `assert s.total == 4 and all(not i.asset_valid and i.key is None for i in s.items) and stale.reconfirm` |

- [x] **Step 2** 运行 `p20_tests signal_items`，确认夹具的真实稿号、四个主键、五个待核后，预期缺选择器、厂家底层待定被计零或误取单侧不可信项时红灯。
- [x] **Step 3** 在 `signal_items.py` 先区分可信无稿与无法核实。共用复核或稿件损坏时保留换版信息且不展示依赖项。其余存在生效替代时整稿重选。不能只凭 `current.state` 推断全稿失信，单侧受损也可能显示“无法核实”。只选可信 `kind='external', code='signal'`，按 `(item_id, position)` 关联全部同项依赖，按计划位置排序。缺信号字段单列，缺页不挡信号。只用 `current.header.asset.asset_code`。从 `judgment`、缺 `rule` 和缺 `underlying` 识别待判断，按未核实的未排除 Other 等实际遮蔽范围决定总数。局部诊断保留可信明细，不能推知全稿时 `total=None`。无稿、重选、共用证据失信均不估数。
- [x] **Step 4** 运行 `p20_tests signal_items activation_items activation_current document_items`，应为 `OK`。用 `assertNumQueries(0)` 包裹选择器。对照原 `problems, replacements, reference, coverage, counts` 均未改写，非信号依赖仍在。
- [x] **Step 5** 提交 `p20_commit "Select verifiable signal items from current activation gaps" signal_items.py tests/signal_plan_fixtures.py tests/test_signal_items.py`。

### Task 5: 逐项保存三层证据并选取首个适用主因

**Files:** `signal_compare.py`、`tests/test_signal_compare.py`。

**Interfaces:**
- Consumes: `select_signals(current: Current) -> Selection` 的 `SignalItem`，`build_catalog(prepared: Prepared) -> Catalog` 和 `lookup_signals(catalog: Catalog, *, key: SignalKey, owner_key: str) -> Matches`。
- Produces: `compare_signal(item: SignalItem, catalog: Catalog) -> SignalResult`。`SignalResult(item, matches: Matches | None, fields, findings, rank: int, conclusion: str)`。`fields` 逐行保留字段名、行位置、双方原值与 `same / different / plan_missing / candidate_missing / both_missing`。`findings` 为按顺位、位置排列的 `Finding(code: str, rank: int, positions: tuple[int, ...], reason: str, advice: str)` 元组。`rank` 为单项顺位，`conclusion` 用设计原文。

- [x] **Step 1** 除另述外用第 18 行对照 M02。“直接”指同信号且明确为 M02，“未标”指省略 Task ID。逐个写下列变体，复查信号定位、归属、规则内容三层。`ranks` 表示按表中顺序分别运行所得主因。对 T2、T3 的输入另写 `test_lookup_outcomes`，断言 `assert (joint, interference, incomplete, conflicts) == ((8,13),(5,2,13,13),(5,5),(2,7,5))`，最后三例对应设计第 4.3 节字段冲突示例。补测四字段去首尾空白后相符、改名或来源取 8、改触发或复位取 3。

| 编号 | 测试方法 | 输入和检查点 | 关键断言 |
|---|---|---|---|
| SIG09 | `test_direct_and_consistent_extra` | 直接和未标相同，保留两种依据。另验只取 18、20 时 M02、O01 都相符 | `assert r.rank == 13 and len(r.matches.direct) == len(r.matches.untagged) == 1 and not c.duplicates` |
| SIG10 | `test_unassigned_can_affect_owner` | 直接相符，未标改自动复位。本例 O01 计划也设高温报警／自动复位，再加与未标行同文的 O01 直接行，未标行不转移 | `assert ranks == (4,4,13) and direct_same` |
| SIG11 | `test_direct_difference_first` | 直接行改自动，未标与计划同文，明确差异和可能影响并列 | `assert r.rank == 3 and {3,4} <= reasons` |
| SIG12 | `test_one_untagged_rule` | 仅一套相符未标，再加同文副本，多项可共用 | `assert ranks == (12,12) and len(c.duplicates) == 1 and not c.ambiguous` |
| SIG13 | `test_two_unassigned_rules` | 两套完整未标，一套相符。两个位置均可追溯 | `assert r.rank == 4 and len(c.ambiguous) == 1 and not c.conflicts and positions == (1,2)` |
| SIG14 | `test_other_owner_only` | 仅 O01 同信号，再加 T2 的 M02，仍缺本任务资料 | `assert ranks == (9,9) and not r.matches.direct` |
| SIG15 | `test_conflict_beats_votes` | 同任务复位不同，未标支持其一。再令两字段均冲突，另测第二行缺复位、触发仍冲突 | `assert ranks == (2,2,2) and group_counts == (1,1,1) and missing_reset` |
| SIG18 | `test_never_join_fragments` | 只缺一项、互补两行、再加完整行、仅缺辅助资料。另验直接和未标相同加残缺未标，补齐后形成第二套 | `assert ranks == (7,7,7,13,7,4) and ambiguity_counts == (0,1)` |
| SIG20 | `test_unique_unassigned_difference` | 未标复位不同，有或无 T2 线索。改为仅设备 B、仅 A 同名异源 | `assert ranks == (11,11,10,8)` |
| SIG23 | `test_plan_missing_fields` | 四字段逐一两侧都缺，前两种定位缺失不查找，后两种仍列双方缺失。另取四项样例，仅缺 M03 页码，候选对 M03 只给 22 | `assert ranks == (6,6,6,6,13) and looked_up == (False,False,True,True,True) and counts == (1,5,4)` |
| SIG24 | `test_all_blockers` | 待重确认、计划缺来源兼坏表头，先恢复表头再重确认。受阻时不关联候选 | `assert ranks == (1,1,6) and len(blockers) == 2 and "source" in first.item.missing and first.matches is None` |
| R4 | `test_reuse_without_consumption` | 18 去 Task ID，依次核对 M02、O01 再反向。另加 M02 直接相符行。两项都可见位置 1，按 SIG12 校正 | `assert untagged == {"M02":12,"O01":11} and with_direct == {"M02":13,"O01":11} and used == ((1,),(1,))` |

- [x] **Step 2** 运行 `p20_tests signal_compare`，预期缺单项结论、被未标行覆盖或丢失次要原因时红灯。
- [x] **Step 3** 按上述签名写 `signal_compare.py`。先累计表头、编号、重确认阻断及计划缺项。受阻或缺计划定位字段时不调用查找。否则仅从同行事实判定，按下表保留所有适用原因，选最小顺位。直接行差异按有效字段独立比较。只有可定位、可归属或合法未标的残缺规则才取 7。对照用清理值，展示已存原文、候选原文、输入位置、原行及具体核实建议。

  | 顺位 | 进入条件，须先满足查找和证据前提 |
  |---|---|
  | 1、2、3 | 受阻、同一明确任务字段冲突、直接行任一可信字段不同 |
  | 4、5 | 多套完整未标，或一套完整未标与直接行可信字段不同。其次为身份或定位无法排除的干扰 |
  | 6、7 | 计划四字段缺失、候选规则不完整。残缺未标本身不产生 4 |
  | 8、9、10 | 无精确且有近似、精确但只有他项、查找完成且无精确无线索无潜在影响 |
  | 11、12、13 | 无直接行且唯一完整未标不同、同条件下相符、有完整直接行相符。均无更高主因才能作为结论 |

- [x] **Step 4** 运行 `p20_tests signal_compare signal_lookup signal_items signal_catalog`，应为 `OK`。核对 1–13 均有真实断言。已知冲突不得按票数、末行、完整度或计划文字代选。不得用其他任务的规则作证。
- [x] **Step 5** 提交 `p20_commit "Compare signal ownership and rules without losing concurrent findings" signal_compare.py tests/test_signal_compare.py`。

### Task 6: 汇总四层统计、全部并存问题和整体结论

**Files:** `signal_report.py`、`tests/test_signal_report.py`。

**Interfaces:**
- Consumes: `build_catalog(prepared: Prepared) -> Catalog`、`select_signals(current: Current) -> Selection`、`compare_signal(item: SignalItem, catalog: Catalog) -> SignalResult` 和原 `GapReport`。
- Produces: `build_signal_report(catalog: Catalog, gaps: GapReport) -> SignalReport`。`SignalReport(catalog, gaps, selection, items: tuple[SignalResult, ...], counts: tuple[int, int, int, int], issues, rank: int, conclusion: str)`。`issues` 是按问题代码归并的不可变索引，列明细身份、数量和相关候选位置。`rank` 是整体顺位。前两层取 `catalog.row_counts, catalog.group_counts`，第三层取 `counts, selection.total`，第四层始终取 `gaps.current.counts`。

- [x] **Step 1** 用 T4 第 2 稿和 T1 整表。单项场景只保留表述中的适用状态项。所有输入在组装前备好，`assertNumQueries(0)` 内完成报告和遍历。仅编号不可用且受模型校验限制的变体，可用 `dataclasses.replace` 从真实 `GapReport` 派生，正常改号和历史快照仍走真实服务。分别检查明细主因、各问题涉及的项目身份、证据和补法。`q` 指清单质量顺位。

| 编号 | 测试方法 | 输入和检查点 | 关键断言 |
|---|---|---|---|
| SIG02 | `test_header_stops_only_item_checks` | 标识、版本、清单来源分别无效。两条冲突候选配两项可信状态。清单能计冲突，项目不能计冲突或缺信号 | `assert q == 1 and r.rank == 4 and r.counts == (0,0,0,2) and len(r.catalog.conflicts) == 1 and not project_conflicts` |
| SIG29 | `test_current_asset_only` | 同一 UUID 从 A 改 A-01，原清单不得沿旧号匹配。仅大小写或边缘空白仍匹配，历史仍 A。空编号已知四项受阻，另测零项 | `assert new.counts == (0,0,4,0) and folded.counts == (2,1,1,0) and blank.counts == (0,0,0,4) and blank.rank == 5 and zero.rank == 8` |
| SIG31 | `test_four_layers` | 第 2 节整表、仅修正 23、再为 21 填 O02。三次保留 24 并核原报告对象，移除 19 不改相符 | `assert counts == [(2,1,1,0),(3,1,0,0),(4,0,0,0)] and ranks == [7,9,10] and all(x.gaps is gaps and x.gaps.current.counts == (0,5,4) for x in reports)` |
| SIG32 | `test_one_item_many_reasons` | 另造 18、19 直接相符重复，20 同任务复位相反，21 同任务缺来源复位相反，22 未标高温预警／自动复位。清单只计前四行，项目保留全部 | `assert problems == (1,2,3,4) and groups[-3:] == (1,1,0) and item.rank == 2 and affected == (1,1,1) and r.counts == (0,0,1,0)` |
| SIG33 | `test_direct_difference_and_unassigned` | 直接差异、未标相符，复制未标并换序。保留两种事实 | `assert ranks == (3,3,3) and all({3,4} <= codes for codes in reason_sets) and totals == (1,1,1)` |
| SIG34 | `test_uncertain_not_absent` | 只有缺来源的 M02，补同源、异源。保留原位置和补法 | `assert ranks == (5,13,8) and not definite_absence` |
| SIG35 | `test_partial_with_known_conflict` | 维护受损，可信点检只有 O01 且它有直接冲突。正式小计按实保留 | `assert r.rank == 5 and r.selection.total is None and r.counts == (0,0,1,0) and r.items[0].rank == 2 and r.gaps == gaps` |
| SIG36 | `test_three_independent_priorities` | 依次用整稿坏兼换版、换版兼坏表头、无稿兼坏表头、局部坏兼坏表头、局部坏兼待定、待定兼冲突、仅冲突、可信零、未标相符、全直接相符 | `assert overall == tuple(range(1,11)) and quality_covered == set(range(1,6)) and item_covered == set(range(1,14))` |

- [x] **Step 2** 运行 `p20_tests signal_report`，预期尚无汇总、问题行重复相加、把未知补零或用清单冲突覆盖整体范围时红灯。
- [x] **Step 3** 在 `signal_report.py` 实现组装。按明细身份去重，顺位 13、12、2–11、1 各入一类。名称、来源、触发、复位差异、双侧缺项、明确冲突、归属歧义、残缺干扰和未找到信号或任务按类分别去重。`affected` 依次为明确冲突、残缺干扰、未归属影响。单项有顺位 4 事实就计项目歧义，只有一套无直接行的未标规则免计。三定位皆坏的候选集中列明影响范围，保留逐项关联。顺序按计划位置、原因顺位、输入位置。

  整体依次判断资料失信、须重选、无稿、表头无效、部分核对（含编号不可用使已知项受阻）、待判断、有待澄清或未试核、可信零、两种相符中至少一项未明确、非空且全明确。按设计第 6 节返回原文。仅完整可知时四类之和等于总数，范围不适用时不展示虚构总量。保留正式限制和已知冲突重点提示。另以整表 M03 核对位置 5、6 和原行 22、23，两行同触发、人工／自动复位冲突、复位依据核实建议及并存的厂家文件和信号待核。
- [x] **Step 4** 运行 `p20_tests signal_report signal_compare signal_items signal_catalog activation_current`，应为 `OK`。复用 T5 变体在报告层覆盖 13 个顺位。整表初次问题原行 `(18,19,22,23,24)`，三次重复／冲突组 `(1,1) → (2,0) → (2,0)`，质量始终 3。换序仅改变追溯次序，重复执行整份值相等。
- [x] **Step 5** 提交 `p20_commit "Assemble four signal summaries and preserve the original gap report" signal_report.py tests/test_signal_report.py`。

### Task 7: 接入唯一只读入口并验证旧调用和事务所有权

**Files:** `asset_plan_signals.py`、`tests/test_asset_plan_signals.py`、`tests/test_signal_transactions.py`。

**Interfaces:**
- Consumes: `prepare_signals(candidate: SignalList) -> Prepared` → `build_catalog(prepared: Prepared) -> Catalog` → `read_plan_activation_gaps(asset_id: UUID) -> GapReport` → `build_signal_report(catalog: Catalog, gaps: GapReport) -> SignalReport`。
- Produces: `asset_plan_signals.preflight_plan_signals(asset_id: UUID, *, candidate: SignalList) -> SignalReport`。下表后两行放事务模块。仅此服务入口对外供内部代码调用。

- [x] **Step 1** 用 T4 合成稿走公开调用。先验第 2 节全部输出，再改一个条件复查。历史损坏与来源不可重验分别沿用 `test_activation_baseline` 和 `test_simulation_chain` 的隔离夹具。模拟送审用 `prepare_plan_review`、`submit_plan_review`、`decide_plan_review` 建立状态。核对完成或退回后编辑显式传 `expected_round`，以实际末轮为准。参考 [只读断言](../../../apps/maintenance/tests/test_activation_service.py)、[事务观察](../../../apps/maintenance/tests/test_document_transactions.py) 和 [快照测试](../../../apps/maintenance/tests/test_simulation_snapshot.py)。

| 编号 | 测试方法 | 输入和检查点 | 关键断言 |
|---|---|---|---|
| SIG01 | `test_public_contract` | 非法和不存在 UUID 沿用原错误。缺参数、无序记录、缺集合均 TypeError。空集合有效，已完整定位的唯一项待澄清 | `assert codes == ("asset_not_found","asset_not_found") and empty.catalog.quality == 2 and empty.items[0].rank == 10 and empty.counts == (0,0,1,0)` |
| SIG27 | `test_simulation_never_unlocks` | 未送审、待审、退回、完成、解锁修改、不可原样重送，另验待审换版要求有理由退回。调用两侧对照锁定和重送条件 | `assert states_before == states_after and replaced.rank == 2 and "有理由退回" in replaced.gaps.simulation.notice` |
| SIG28 | `test_frozen_history_and_damage` | 快照人工复位，现稿与候选改自动。分测坏快照、来源无法重验、归属异常，核对部分可比与停写提示 | `assert current_item.rank == 13 and historical == "人工复位" and bad.snapshot is None and partial.snapshot == frozen and not foreign_rows` |
| SIG30 | `test_candidate_cannot_clear_gaps` | 固定计划换相符、冲突、空、版本。再按服务合法改为非状态规则并去除旧字段，移出该项 | `assert all(r.gaps == original for r in variants) and old_item_id not in remaining_ids` |
| SIG37 | `test_no_side_effects` | 待审和解锁前后按表比较计数、末行、锁和历史。检查业务 SQL 及文件、网络、业务日志、缓存、调度和通知调用 | `assert before == after and not writes and not row_locks and not external_actions` |
| SIG38 | `test_constant_query_cost` | 同稿同环境 10、100、1000 行含重复、异设备、冲突。监听入口实际引用并以真实缺口读取为对照。遍历及复制零 SQL | `assert query_counts == [baseline]*3 and calls_per_read == [(1,1,0)]*3 and lazy_queries == 0` |
| SIG39 | `test_legacy_contract_and_v1` | 旧缺口、日历、班表、厂家、编辑、送审分别核对签名、返回、错误和读取义务。旧快照解码、核验、重编码 | `assert payload["format"] == 1 and pack(unpack(payload,digest)) == (payload,digest) and signal_calls == 0` |
| SIG40 | `test_no_overrides_or_mutable_state` | 传旧稿号、快照、行选择、强制通过、消项参数逐个 TypeError。递归冻结检查，改列表与行后独立重读 | `assert first == second and asdict(first) == saved and fresh != first and not forbidden_fields` |
| 补验 | `test_transaction_ownership` | 独立、已有 atomic、手动关闭自动提交，含手动首次写之前。逐条观察所有业务 SELECT，提交和回滚由调用者决定 | `assert selected and set(selected) == {expected} and settings() == previous and caller_rollback_restored` |
| R5 | `test_failure_keeps_caller_transaction` | 已有和手动事务内改名称，触发不存在设备的业务错误。继续读出临时值后调用方回滚。另测数据库错误原样传播 | `assert code == "asset_not_found" and visible == "临时值" and restored == original` |

- [x] **Step 2** 运行 `p20_tests asset_plan_signals signal_transactions`。预期公开契约尚缺、读次数异常或报告引用可变对象时红灯。独立对照查询和写夹具须放在观察窗口外。
- [x] **Step 3** 在 `asset_plan_signals.py` 按消费顺序连接四个调用，原样传播错误，保留同一个 `GapReport`。观察 `CaptureQueriesContext` 中的业务语句，拒绝写入与 `FOR UPDATE / NO KEY UPDATE / SHARE / KEY SHARE`，用 `ReadOnly.assert_frozen` 递归核验，监视外部动作边界。`calls_per_read` 依次记录准备、缺口入口、`activation_consistency.read_ledger` 次数。禁止另查设备、型号、制造商、更新时间，禁止包裹新事务或重试。对既有入口不打补丁改变返回。

  事务观察用 `connection.execute_wrapper`。`settings()` 取自动提交、隔离级别、只读状态。独立 PostgreSQL 的 `expected=(False,"repeatable read","on")`，原生游标观测事务时间戳集合大小为 1。其余为 `(False,*previous[1:])`。SQLite 每条业务读取都检查 `connection.connection.in_transaction`。调用后设置不变。错误路径用 `finally` 由调用者恢复手动事务。
- [x] **Step 4** 运行 `p20_tests asset_plan_signals signal_transactions activation_service asset_plan_calendar asset_plan_roster asset_plan_documents simulation_edits simulation_preparation simulation_snapshot`。再按文末启动、核验私有库，跑 `p20_pg_tests asset_plan_signals signal_transactions` 后停机。应为 `OK`，新事务用例双库均实际通过，无读写或旧契约回归。
- [x] **Step 5** 提交 `p20_commit "Expose a read-only signal preflight using one complete activation report" asset_plan_signals.py tests/test_asset_plan_signals.py tests/test_signal_transactions.py`。

### Task 8: 验证单次交错提交的完整读点

**Files:** `tests/signal_race_fixtures.py`、`tests/test_signal_races.py`。

**Interfaces:**
- Consumes: `preflight_plan_signals(asset_id: UUID, *, candidate: SignalList) -> SignalReport`、T4 `SignalPlanFixture`。复用 [transaction_mode、independent_commits](../../../apps/maintenance/tests/test_document_races.py) 及 [interleave](../../../apps/maintenance/tests/test_simulation_read_races.py)。
- Produces: 仅测试用 `SignalRaceFixture(SignalPlanFixture)`，`read_signals(self) -> SignalReport` 读 `self.asset.pk` 和 `self.candidate`，`check_change(self, write: Callable[[], None]) -> tuple[SignalReport, SignalReport, SignalReport]` 依次返回 `before, during, fresh`。三组 `TransactionTestCase` 分别设 `mode='standalone' / 'outer' / 'manual'`，仅真实多连接用例在非 PostgreSQL 跳过。

- [x] **Step 1** 按下表分批写独立测试，每个方法在三种模式运行，至少 36 个组合。每个变体单独重建初态。默认 T4 完整第 2 稿、候选第 2 节，单次写方事务用 `transaction.atomic()` 包住全部业务写入。下表断言取独立新读 `fresh`，另按下方统一断言核对 `during`。配置更新给全量字段和当前 `number=1, review=1`。选稿后从实际新版本重取条目主键、复核和配置起始号。

| 编号 | 测试方法 | 输入和检查点 | 关键断言 |
|---|---|---|---|
| C01 | `test_code_change` | 用 Asset.save 更新 A 为 A-01 并同步规范键。候选仍 A，旧号不作别名 | `assert asset.asset_code == "A-01" and fresh.counts == (0,0,4,0)` |
| C02 | `test_name_change` | 只更新设备名称，各区身份一致 | `assert asset.name == "新名称" and asset.id == pk and fresh.counts == before.counts` |
| C03 | `test_new_draft` | 从已有第 1 稿分别只保存 T4 新稿、同一写事务另完成复核与状态配置。另从第 2 稿移除旧信号项。查稿号、版本主键和条目集合 | `assert pending.selection.pending and not pending.items and configured.counts == (2,1,1,0) and removed_id not in new_ids` |
| C04 | `test_judgment_change` | 对 M02 用 Judgment 分测排除、重判适用，另复核他项保留 M02。review 明传 draft_number=2, expected_number=1 | `assert excluded_absent and reconfirmed.rank == 1 and retained.rank == 13 and header.review_number == 2` |
| C05 | `test_maintenance_batch` | maintain 同时改 M02 触发和复位，取计划两字段的同批原文 | `assert pair == ("高温预警","自动复位") and header.config_number == 2 and m02.rank == 3` |
| C06 | `test_inspection_batch` | inspect_save 改 O01 为高温报警／人工复位，维护保持原批 | `assert header.inspection_number == 2 and header.config_number == 1 and o01.rank == 3 and m02.rank == 13` |
| C07 | `test_manufacturer_branch` | M03 改厂家底层日历或每班。保留厂家字段，另给 TIME 加 frequency=daily 或 TIME 加 shift=A、shift_basis=交接前。移除四个状态字段 | `assert not m03_in_results and calendar_codes == {"document","calendar"} and shift_codes == {"document","calendar","schedule","overnight"}` |
| C08 | `test_inspection_exemption` | 用未配置版只判 O01 适用，其他三项全部排除，再配 O01。exempt 新增或已有后 correct，expected_number=1。查豁免动作及内部缺口 | `assert numbers == (1,2) and tasks == ("O01",) and o01.rank == 13 and not record_due` |
| C09 | `test_current_template` | 用 `self.signal_choice.template_id` 预建待审第 2 版，写方只批准。保留原版、现行版、受影响位置和旧参考 | `assert fresh.rank == 2 and not fresh.items and current.reference and current.replacements` |
| C10 | `test_submission` | 只提交模拟送审，核对准备结果 expected、轮次、冻结值及待审锁 | `assert sim.number == 1 and sim.snapshot == snapshot and locked and before.items == fresh.items` |
| C11 | `test_decision` | 用待审回执分别核对完成、附理由退回，核对决定时间、说明、不可原样重送及编辑状态 | `assert sim.decided_at is not None and returned_note == "补核依据" and not locked and before.items == fresh.items` |
| C12 | `test_history_only_template` | 旧轮已核对后建稿移除原模板，只有历史引用的模板获新版。检查历史来源与差异，当前项目不需重选 | `assert old_current_number == 1 and new_current_number == 2 and provenance_changed and not current.replacements` |

- [x] **Step 2** 启动并核验文末私有实例。首跑 `p20_pg_tests signal_races`。快照看见混合结果、提交不在指定窗口或重读次数不符即失败。先核对确有独立提交，跳过和夹具失败均不能作为验收证据。
- [x] **Step 3** 只在测试夹具中完成真实观察。每例先在模式外独立取 `before`。`asset, header, current, sim` 分别取新报告的设备、当前表头、当前稿和模拟送审，`locked` 另用模式外同一稳定状态下的准备结果核对。独立模式用 `interleave(self.read_signals, write, "assets_asset")`，确认首条实际设备 SELECT 已建立只读可重复读快照后放行写方。已有及手动事务核实 READ COMMITTED，用 `with independent_commits() as run` 在首次 `activation_consistency._read_once(asset_id)` 入口、`_point` 完成后调用一次 `run(write)`。包装器仅记录真实返回的 `facts, baseline`，不能伪造证据。退出模式后独立取 `fresh`。仅统计 `during` 期间读线程的 `_read_once`。对照 `fresh.gaps` 与同一稳定状态下既有读取的全值，逐一核对版本、批号、明细、计数、模拟、对照、正式限制及锁定提示。

  ```python
  assert before != fresh
  assert during == (before if mode == "standalone" else fresh)
  assert attempts == (1 if mode == "standalone" else 2)
  assert len(writer_commits) == 1 and reader_pid != writer_pid
  ```

  C07 的 `TriggerChange` 设 `remove=("signal","source","condition","reset")`，恰为旧减新。C09 不能误用仅更新 `self.key` 的 `replace_template`。C10、C11 用 `submit_plan_review(pk, expected=prepare_plan_review(pk).expected, actor=self.actor)` 和 `decide_plan_review(pk, key=receipt.key, action=action, actor=self.peer, note=note)`，动作 `checked / returned`。C12 可沿用 [历史独有模板夹具](../../../apps/maintenance/tests/test_activation_races.py) 的 `SimulationFixture.ready()`、`seed_round("checked")`、`save(self.extra, expected_number=2, expected_round=1)`，再取第 3 稿、保留下来的 Other 点检主键，执行 `self.review(Judgment(pk, "applicable", "班前"), draft_number=3, expected_round=1)` 和 `self.inspect_save`（首批完整状态字段，`expected_round=1`），确认当前至少一项。预建原 `self.key` 第 2 版到待审，交错时只 `resolve(2)`。核 `simulation.templates` 与 `comparison.provenance`，禁止用第一条模板 SELECT 代替前读完成。
- [x] **Step 4** 复跑 `p20_pg_tests signal_races activation_races signal_transactions`，应为 `OK` 且三模式全部实跑。逐例核实际提交点及重读次数，停机。首跑即绿时保留实证。若发生产品缺陷，先保留失败用例，仅在所属信号模块修正并单独复核。既有一致性协议有缺口时报告影响，禁止外层兜底重读。
- [x] **Step 5** 提交 `p20_commit "Verify signal reports across twelve committed changes in three transaction modes" tests/signal_race_fixtures.py tests/test_signal_races.py`。

### Task 9: 验证两次尝试上限、真实中间值和候选隔离

**Files:** `tests/test_signal_evidence.py`。

**Interfaces:**
- Consumes: `SignalRaceFixture.read_signals(self) -> SignalReport`，`preflight_plan_signals(asset_id: UUID, *, candidate: SignalList) -> SignalReport`。观察 [activation_consistency.py](../../../apps/maintenance/activation_consistency.py) 中 `_point(asset_id)`、`_read_once(asset_id)` 和 `read_ledger`。
- Produces: 仅测试用 `observe_attempts(self, writes: tuple[Callable[[], None], ...], *, restore: Callable[[], None] | None = None) -> SignalReport`。测试实例按时间记录实际前读、业务读取、写方提交、重读与错误，失败原样抛出。F5 在首轮真实业务读取后执行候选变更及写入。

- [x] **Step 1** F1–F5 以 T8 的已有和手动事务分别运行。F3 加独立快照对照。F7 只变一个字段，三模式分别运行。F6、F8 的稳定读在双库运行，另验 PostgreSQL 已有事务。`attempts` 为实际业务尝试次数，`public_reads` 为信号入口调用原缺口服务的次数。

| 编号 | 测试方法 | 输入和检查点 | 关键断言 |
|---|---|---|---|
| F1 | `test_rename_then_maintenance` | 两次前读完成后依次独立提交设备改号、维护触发变更。每轮中间证据都不同，完整核查失败 | `assert code == "activation_gaps_changed" and attempts == 2 and public_reads == 1 and not returned` |
| F2 | `test_inspection_then_draft` | 首轮改点检，次轮建第 3 稿，显式 expected_number=2。不得返回旧配置配新计数 | `assert changes == ("inspection","draft") and attempts == 2 and code == "activation_gaps_changed" and not returned` |
| F3 | `test_observed_aba` | 前读 A，提交 B，实际 facts.report.asset.asset_code 读 B，返回校验前提交恢复 A。次轮稳定。独立快照始终 A 可一次成功 | `assert commits == ["B","A"] and first_and_retry == ("A","A") and used == ["B","A"] and attempts == 2 and result == stable_a` |
| F4 | `test_only_simulation_changed` | 只提交送审或只作决定。逐项文字不变仍需看链、末轮、时间、决定、来源和历史对照 | `assert before.items == result.items and before.gaps.simulation != result.gaps.simulation and result == fresh and attempts == 2` |
| F5 | `test_one_candidate_across_retry` | 第一次读取后改原行、版本并打乱列表，再独立改名称使后校验失配。两次使用最初清单 | `assert attempts == 2 and preparations == public_reads == 1 and result.catalog == saved_catalog and fresh.catalog != saved_catalog` |
| F6 | `test_persistent_damage` | 维护末批 1，TriggerCounter._writer.filter(version=self.version).update(number=3)。配置稳定受损，点检仍可信 | `assert tasks == ("O01","O02") and result.rank == 5 and result.selection.total is None and attempts == 1` |
| F7 | `test_irrelevant_ledger_fields` | 用 queryset.update 分别只改 model、manufacturer，独立查实已改，保持编号名称及时间不动。核实无厂家专项 SQL | `assert changed and before == during == fresh and attempts == 1 and ledger_calls == 0` |
| F8 | `test_reports_stay_detached` | 同证据读两次，保存完整值。随后改行、列表和台账，遍历并复制旧报告零 SQL | `assert asdict(first) == asdict(second) == saved and fresh != first and old_queries == 0` |

- [x] **Step 2** 启动并核验新的私有实例。先跑 `p20_pg_tests signal_evidence`，再跑 `p20_tests signal_evidence`。中间 B 已实际使用却未作废、第三次尝试、旧报告跟随输入变化均应使测试失败。检查写方真实提交和每轮实际业务证据。
- [x] **Step 3** 在测试中对真实函数作限时观察。`independent_commits` 在每轮前读结束、业务读取开始时依次放行写方（F5 除外），前读 A 与次轮前读 A 根据每次业务尝试之前最近的 `_point` 记录。F3 用 `restore` 在首轮原函数返回后、包装器交还结果前提交 A。F5 在该时间点变更输入并提交名称。F3 的独立快照对照在首条设备 SELECT 后、原读取结束前由独立连接完成两次提交，断言 `assert used == ["A"] and attempts == 1`。F1、F2 要有两轮各自不一致的证据。两组各加一次恢复对照，只做首轮提交，第二轮保持稳定，分别在已有与手动事务下断言 `assert attempts == 2 and public_reads == 1 and result == fresh`，核对丢弃首轮全部证据。中间已不符可提前作废，不要求首轮额外后读。稳定损坏触发的 `_read_facts` 补证不算完整业务尝试。F7 单独验等值，不能调用要求前后不同的 `check_change`。超时、无实际变更、线程未退出均失败。尊重其他隔离级别的可见性和历史只追加、版本单调约束，不保证发现未被观察的特权原位改写又恢复。
- [x] **Step 4** 复跑 `p20_pg_tests signal_evidence signal_races activation_consistency`，再执行文末全部新增模块专项，应为 `OK`。逐个查验 F1–F8，区分错误和局部诊断。停机后按 T8 同样方式处理任何实质缺陷，回归保护不得以添加生产重试换取通过。
- [x] **Step 5** 提交 `p20_commit "Verify bounded signal reads and immutable evidence across retries" tests/test_signal_evidence.py`。

## 双库验收和整分支审查

以下是本轮隔离验证流程。T7、T8、T9 和最终验收各用一个新私有实例。先定义上文 zsh 函数。每段单独检查退出码，启动失败也检查本次目录的进程状态。任一步失败停止后续测试，仍须按停机段关闭已启动的本轮实例。仅使用合成数据，不访问业务实例，不将数据库文件或日志写进仓库。

**启动**　确认 `server started`。私有临时目录仅当前用户可访问，禁用 TCP。

```sh
PG_BIN=/opt/homebrew/opt/postgresql@16/bin
P20_DIR=$(mktemp -d /private/tmp/tpm-p20-db.XXXXXXXX) &&
[[ "$P20_DIR" == /private/tmp/tpm-p20-db.???????? ]] && test -O "$P20_DIR" && test -d "$P20_DIR" &&
"$PG_BIN/initdb" -D "$P20_DIR/data" -U "$(id -un)" -A trust -E UTF8 --locale=C &&
"$PG_BIN/pg_ctl" -D "$P20_DIR/data" -l "$P20_DIR/server.log" -o "-h '' -k $P20_DIR -p 55620" -w start
```

**核验**　只建私有空库。每次运行 Django 前验证路径、端口、用户名、数据库名、本地套接字及 PostgreSQL 主版本。预期 `System check identified no issues`。

```sh
export DB_HOST="$P20_DIR" DB_PORT=55620 DB_USER="$(id -un)" DB_NAME=tpm_p20 DB_PASSWORD="" ALLOWED_HOSTS=testserver,example.test
p20_pg() {
  local actual
  [[ "$P20_DIR" == /private/tmp/tpm-p20-db.???????? ]] && test -O "$P20_DIR" && test "$DB_HOST" = "$P20_DIR" && test "$DB_PORT" = 55620 &&
    test "$DB_USER" = "$(id -un)" && test "$DB_NAME" = tpm_p20 && test -S "$P20_DIR/.s.PGSQL.55620" || return 1
  actual=$("$PG_BIN/psql" -XAt -v ON_ERROR_STOP=1 -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -c "SELECT current_database(), current_user, current_setting('data_directory'), inet_server_addr() IS NULL, current_setting('server_version_num')::int / 10000") || return 1
  test "$actual" = "tpm_p20|$DB_USER|$P20_DIR/data|t|16" &&
    "$PY" manage.py "$@" --settings=config.settings
}
p20_pg_tests() {
  local part
  local -a labels
  labels=()
  for part in "$@"; do labels+=("apps.maintenance.tests.test_${part}"); done
  p20_pg test -v 2 "${labels[@]}"
}
[[ "$P20_DIR" == /private/tmp/tpm-p20-db.???????? ]] && test -O "$P20_DIR" && test -S "$P20_DIR/.s.PGSQL.55620" &&
"$PG_BIN/createdb" -h "$P20_DIR" -p 55620 -U "$DB_USER" tpm_p20 &&
p20_pg check
```

**专项**　T7、T8 执行各自命令。T9 另跑以下十模块，SQLite 仅可跳过依赖 PostgreSQL 的测试，PostgreSQL 全部实跑并通过。

```sh
P20_MODULES=(signal_input signal_catalog signal_lookup signal_items signal_compare signal_report asset_plan_signals signal_transactions signal_races signal_evidence)
p20_tests "${P20_MODULES[@]}" && p20_pg_tests "${P20_MODULES[@]}"
```

**停机**　每轮单独执行。确认 `server stopped`、本轮 PID 文件和套接字消失。禁止对未确认路径或其他实例操作。

```sh
[[ "$P20_DIR" == /private/tmp/tpm-p20-db.???????? ]] && test -O "$P20_DIR" &&
test -d "$P20_DIR/data" && test -f "$P20_DIR/data/postmaster.pid" &&
test "$(sed -n '2p' "$P20_DIR/data/postmaster.pid")" = "$P20_DIR/data" &&
"$PG_BIN/pg_ctl" -D "$P20_DIR/data" -m fast -w stop &&
test ! -f "$P20_DIR/data/postmaster.pid" && test ! -S "$P20_DIR/.s.PGSQL.55620"
```

**整分支审查与交付**

- [x] 固定 `git rev-parse HEAD`。以用户最终批准的计划提交为实施起点，对照 `git status -sb`、`git log --oneline 96d2ed1..HEAD` 和 `git diff --stat 6cc20b4 HEAD`。请未参与实施的审查者逐项复查设计、60 组及 R1–R5。重点复现跨任务误配、残缺可信字段冲突、未知数误记零、历史独有模板及实际使用过的中间值变化。
- [x] 对确认的问题逐项记录位置、影响和最小反例，补失败回归、最小修复、复跑并单独提交。审查者复核修订。通过 `git diff --name-status 96d2ed1 HEAD -- apps` 核对仅有文件表内新增项，既有入口、`AssetRef`、事务协议及快照代码无改动。
- [x] 锁定复核后干净提交，用同一提交重新启动、核验新实例。运行以下全量检查。系统检查零问题、两库均 `No changes detected` 且测试 `OK`。结束后执行停机段。

```sh
./scripts/codex-check && git diff --check 6cc20b4 HEAD &&
"$PY" manage.py check --settings=config.test_settings &&
"$PY" manage.py makemigrations --check --dry-run --settings=config.test_settings &&
p20_tests > "$P20_DIR/sqlite.log" 2>&1 &&
p20_pg check && p20_pg makemigrations --check --dry-run &&
p20_pg_tests > "$P20_DIR/postgresql.log" 2>&1
```

- [x] 按 `-v 2` 完整测试名核对两库发现集合。与第十九阶段 1,387 项基线对比并解释增量。记录通过、跳过及理由、耗时、错误、退出码和停机证据。要求零失败、零错误、无共同跳过，逐个列出 SIG01–SIG40、C01–C12、F1–F8 的方法、变体、读写时序和实测库。60 是验收组数，三模式和多变体分别核验。
- [x] 汇总每项红绿或回归证据、提交、独立审查与修复、双库结果和现场待核事项。仅更新本计划、`STATUS.md`、[Task 12 待办](2026-11-30-equipment-maintenance-backlog.md)，运行 `./scripts/codex-check` 和 `git diff --check` 后按路径提交记录。未验证或未解决的项目保持开放。保留本地分支和工作树交用户验收，不推送、不合并。

## 实施与验收记录

### 逐项提交与独立审查

用户批准 `48ad779` 并选择方案 A。每项由新的实施者完成，另一位审查者独立核对需求和代码质量。以下为逐项实测。各轮回归范围有重叠，不能相加推算全量。命令标签和输入变体见上文各任务。

| 任务及提交 | 先确认的缺口或保护条件 | 复跑和审查 |
|---|---|---|
| T1 `3b78fb8` | 缺入口时 5 处断言失败。再现调用者删去字段造成的属性错误 | 11/11。补齐缺值诊断，异形值不调用用户转换函数，重复出现的对象按位置保留。审查通过 |
| T2 `40601dd` | 入口缺失，6 项含子例触发 13 处断言失败 | 11/11。分字段判断冲突，坏出处不抹去可核实出处。审查建议的单行缺复位计组在 T5 补验 |
| T3 `099b688` | 仅精确和近似匹配时遗漏可能干扰的第 9 个位置 | 10/10。复核同一行三字段联合定位、无效任务和已知异任务的排除边界。审查通过 |
| T4 `53ae251`、`bf6723f` | 确认四项原缺口后缺少选择器。校正夹具以替换当前选用的模板 | 29/29。审查发现另读报告无法证明原对象未变。增加对同一 `Current` 的深复制前后比较，6/6，零额外查询，复审通过 |
| T5 `b4f49a1` | 曾将他项资料判成未明确归属、将计划缺项判成候选缺项、让冲突盖过无效表头 | 31/31。13 个顺位均核对。单独一条明确任务缺复位仍计 1 组、完整规则 0 套。R4 两组顺序均复核 |
| T6 `3302052`、`e8293c2` | 受损范围和空编号曾误取整体第 7 顺位，问题索引和影响范围缺失 | 47/47。审查发现 SIG31 原测试移除的是第 18 行。改为移除第 19 行，确认 M02 仅剩原行 18，10/10，复审通过 |
| T7 `d76b85f` | 公开契约及事务所有权两项先因缺少入口失败。接通后验证单次固定输入和单次缺口调用 | SQLite 62/62，PostgreSQL 12/12。10、100、1,000 行候选的查询次数相同。三种事务、调用方回滚、零延迟查询、旧查询和第 1 版快照通过 |
| T8 `9d2c119` | 对既有只读快照与一致性校验增加真实交错提交，不改生产重试机制 | PostgreSQL 57/57，含旧回归 75/75。每例一次独立提交，写方与读方进程号不同。审查复核了历史模板的提交窗口 |
| T9 `7cdb6e9`、`3180e71` | F1–F8 既有行为首次即通过。两轮业务值相等时，仅用值比较尚不能证明已丢弃首轮 | PostgreSQL 26/26、90/90。补验报告只用第二轮两个实际对象构建一次，返回同一缺口对象。两次失效不构建报告。26/26，复审通过 |

**验收口径校正。** 原计划 R4 在只有未标行时将 M02 写为顺位 13。按已批准设计第 4.2、6 节和 SIG12，单独复用第 18 行去掉任务编号后的规则，M02 为 12、O01 为 11。再加明确属于 M02 的相符记录后才是 13、11。两个方向核对都保留同一位置，无自动分配。

**并发实测。** C01–C12 在独立、已有和手动事务中各跑 19 种变化。C03 区分仅建稿、一次提交配齐和移除，C04 区分排除、待重确认和保留，C07 分日历与每班，C08 分新增与更正，C11 分完成与退回。其余各一例。独立只读可重复读快照建立后提交，业务尝试 1 次，保留完整旧报告。已有和手动 READ COMMITTED 在前读完成后提交，尝试 2 次，整份结果等于新读。C09 整稿重选，C12 仅更新历史模板对照。

下表的四元组按设备编号、稿号、维护批号、点检批号排列。每次只准备一次候选并调用一次正式缺口入口。

| 场景 | 实际读写顺序与结果 |
|---|---|
| F1 | 前读 A/2/1/1，改号后读 B/2/1/1。次轮前读 B/2/1/1，改维护后读 B/2/2/1。两次不一致，返回 `activation_gaps_changed`。仅首轮变化时返回第二轮完整报告 |
| F2 | 前读 A/2/1/1，改点检后读 A/2/1/2。次轮前读 A/2/1/2，建稿后读 A/3/0/0。两次不一致同样提示刷新。只改点检时次轮恢复 |
| F3 | 写方依次提交 B 和 A。已有与手动事务的两次前读均为 A，实际业务读取 B、A。首轮作废，次轮返回 A。独立快照只见 A，一次成功 |
| F4 | 仅提交、仅核对完成、仅退回分别触发重读。明细文字不变，轮次、冻结记录、决定、来源和提示随新读点变化 |
| F5 | 首轮读后改候选版本、复位和行顺序，再提交台账名称变化。第二轮仍用原第 2 版和原行 18–24，新调用才见第 3 版和倒序 |
| F6 | 维护计数 3、实际末批 1。只读一次，保留点检 O01、O02，整体部分核对，信号全稿数量未知 |
| F7 | 单独改型号或制造商。三模式均只读一次，无专项台账读取，完整报告不变 |
| F8 | 两次同证据结果相同，随后改行、列表和台账。旧报告复制与遍历零查询，值保持原样，重查采用新证据 |

**数据库隔离。** 各轮使用单独的私有 Unix 套接字，端口 55620，无 TCP 监听。T7、T8、T9 及 T9 复核的临时目录依次为 `/private/tmp/tpm-p20-db.rPMwVPiR`、`/private/tmp/tpm-p20-db.tIoSths3`、`/private/tmp/tpm-p20-db.zS40illz`、`/private/tmp/tpm-p20-db.P1mxyE4L`。T8、T9 在等待过程中由协调者完成空库创建，随后重复建库提示已存在。重新核对所属用户、私有路径、库名、套接字、版本和系统检查后再测试。各轮均已停机并验证 PID 文件与套接字消失。

### 整分支审查与整改

一位未参与实施的审查者分段检查了 `ac06b29..3180e71`，包括第十九阶段合并后验收记录、设计、获批计划和 `48ad779` 后的 20 个新增文件。独立复现了不同任务共用同一信号、残缺字段冲突、局部损坏与可信历史并存、仅历史模板换版及首尾编号相同而中间读到 B。其 SQLite 专项 141 项中 60 通过、81 项为 PostgreSQL 专属，多连接结论另据实际 PostgreSQL 运行和时序断言核对。

没有严重问题。下列一项重要和三项轻微发现由一位独立修订者分四次本地提交处理。原审查者仅复核 `3180e71..3e09a19`，确认四项均已解决，未发现新增问题。位置相对 `apps/maintenance/`，行号以复核后提交为准。

| 级别及提交 | 原问题和证据 | 修订与回归 |
|---|---|---|
| 重要 `2e52f39` | SIG26 原有选择器和报告测试没有逐一隔离四种损坏并同时核对候选与可信历史。独立内存探针通过，但缺少持久回归 | [报告测试](../../../apps/maintenance/tests/test_signal_report.py#L172) 新增 4 项，每项各查正常及冲突候选。维护或点检损坏时整体为 5，全稿总数未知，分别保留 O01 或 M02 冲突。豁免损坏时总数为 2，保留 O01 冲突。三种情况四类计数均由 2／0／0／0 变为 1／0／1／0。仅共用复核损坏时整体为 1，不取旧稿。SQLite 51/51 |
| 轻微 `204322e` | SIG12 的未标规则相符时没有核实归属的建议，先复现缺“核实”提示 | [单项结果](../../../apps/maintenance/signal_compare.py#L38) 仅顺位 12 返回本任务归属核实提示，不增加歧义或改变计数。SQLite 45/45 |
| 轻微 `21f186d` | [缺复位断言](../../../apps/maintenance/tests/test_signal_compare.py#L99) 依赖最后一次循环的结果 | 移到对应子例，按原位置 2 和字段核查。SQLite 31/31 |
| 轻微 `3e09a19` | SIG39 原往返核对可能遗漏写入和解码同步漂移 | 从归档的 `6cc20b4` 代码生成单项合成样本，固定[快照与原摘要](../../../apps/maintenance/tests/signal_plan_fixtures.py#L13)，[测试](../../../apps/maintenance/tests/test_asset_plan_signals.py#L32) 逐字核对 M02 和格式 1 往返。SQLite 63/63 |

另以同一历史代码生成四项样本，最终提交解码再编码与原文和摘要完全相等，零 SQL。原摘要为 `2ef4f9e36199c31175c93c549a5453f7fa8d0724ea20ec613fb47c4235b2892d`。候选清单从未写入快照。

### 双库全量验收

预跑采用独立目录 `/private/tmp/tpm-p20-db.gAaAweD3`，两库各发现 1,528 项。SQLite 通过 1,241、跳过 287，PostgreSQL 通过 1,527、跳过 1。期间第九项补强了测试，未将预跑作为最终验收。预跑实例已停机。

2026-12-22（纽约），在干净提交 `3e09a19fc5defb6e7169e724f6f72989267d4c70` 上完成修订后的最终全量。两库采用相同代码、合成数据和 `-v 2`。命令见上文全量验收段，所有退出码均为 0。`./scripts/codex-check` 和 `git diff --check 6cc20b4 HEAD` 通过。两库系统检查均为 0 个问题，`makemigrations --check --dry-run` 均为 `No changes detected`。核对 `48ad779` 后应用目录恰好新增计划所列 20 个文件（7 个业务模块、3 个夹具、10 个测试模块），没有改动已有服务、快照代码、模型或迁移。

| 验收环境 | 发现 | 通过 | 跳过 | 失败 | 错误 | 耗时 |
|---|---:|---:|---:|---:|---:|---:|
| 内存 SQLite | 1533 | 1246 | 287 | 0 | 0 | 111.607 秒 |
| 隔离 PostgreSQL 16.15 | 1533 | 1532 | 1 | 0 | 0 | 260.546 秒 |

两个日志中的完整测试名逐一一致，均无重名、无共同跳过。与上一阶段 1,387 项相比新增 146 项。原十模块专项 141 项，整分支修订增加 4 项独立损坏测试及 1 项历史样本回归。最终新增测试中 SQLite 通过 65、跳过 81，PostgreSQL 全部 146 项通过。预跑的 1,528 项逐名复核，两库各自结果与最终一致。最终实例位于 `/private/tmp/tpm-p20-db.6VFVNnj9`。核实数据目录、库、用户名、主版本和私有套接字后执行。已停机并核实 PID 文件和套接字消失。

### 场景实测索引

下列数字按每组主测试的完整方法名和事务模式计。上文各任务还列有同组内多种输入和独立变体。SIG26 另含 4 项独立损坏测试，SIG39 另含固定历史样本。C03、C04、C07、C08、C11 的附加方法、F1 和 F2 的恢复方法、F4 的决定方法已计入全量。

| 场景 | 主测试与源文件 | SQLite 通过 | PostgreSQL 通过 |
|---|---|---:|---:|
| SIG01 | [test_public_contract](../../../apps/maintenance/tests/test_asset_plan_signals.py) | 1 | 1 |
| SIG02 | [test_header_stops_only_item_checks](../../../apps/maintenance/tests/test_signal_report.py) | 1 | 1 |
| SIG03 | [test_bad_row_keeps_all_fields](../../../apps/maintenance/tests/test_signal_input.py) | 1 | 1 |
| SIG04 | [test_separate_identity_rules](../../../apps/maintenance/tests/test_signal_input.py) | 1 | 1 |
| SIG05 | [test_literal_fields](../../../apps/maintenance/tests/test_signal_compare.py)、[test_literal_fields](../../../apps/maintenance/tests/test_signal_input.py) | 2 | 2 |
| SIG06 | [test_same_row_joint_key](../../../apps/maintenance/tests/test_signal_lookup.py) | 1 | 1 |
| SIG07 | [test_shared_signal_distinct_owners](../../../apps/maintenance/tests/test_signal_catalog.py) | 1 | 1 |
| SIG08 | [test_duplicates_and_remote_conflict](../../../apps/maintenance/tests/test_signal_catalog.py) | 1 | 1 |
| SIG09 | [test_direct_and_consistent_extra](../../../apps/maintenance/tests/test_signal_compare.py) | 1 | 1 |
| SIG10 | [test_unassigned_can_affect_owner](../../../apps/maintenance/tests/test_signal_compare.py) | 1 | 1 |
| SIG11 | [test_direct_difference_first](../../../apps/maintenance/tests/test_signal_compare.py) | 1 | 1 |
| SIG12 | [test_one_untagged_rule](../../../apps/maintenance/tests/test_signal_compare.py) | 1 | 1 |
| SIG13 | [test_two_unassigned_rules](../../../apps/maintenance/tests/test_signal_compare.py) | 1 | 1 |
| SIG14 | [test_other_owner_only](../../../apps/maintenance/tests/test_signal_compare.py) | 1 | 1 |
| SIG15 | [test_conflict_beats_votes](../../../apps/maintenance/tests/test_signal_compare.py) | 1 | 1 |
| SIG16 | [test_exclude_known_mismatch](../../../apps/maintenance/tests/test_signal_lookup.py) | 1 | 1 |
| SIG17 | [test_partial_location_or_bad_task](../../../apps/maintenance/tests/test_signal_lookup.py) | 1 | 1 |
| SIG18 | [test_never_join_fragments](../../../apps/maintenance/tests/test_signal_compare.py) | 1 | 1 |
| SIG19 | [test_independent_trusted_fields](../../../apps/maintenance/tests/test_signal_catalog.py) | 1 | 1 |
| SIG20 | [test_unique_unassigned_difference](../../../apps/maintenance/tests/test_signal_compare.py) | 1 | 1 |
| SIG21 | [test_select_verified_external_signals](../../../apps/maintenance/tests/test_signal_items.py) | 1 | 1 |
| SIG22 | [test_pending_or_known_zero](../../../apps/maintenance/tests/test_signal_items.py) | 1 | 1 |
| SIG23 | [test_plan_missing_fields](../../../apps/maintenance/tests/test_signal_compare.py) | 1 | 1 |
| SIG24 | [test_all_blockers](../../../apps/maintenance/tests/test_signal_compare.py) | 1 | 1 |
| SIG25 | [test_latest_or_no_scope](../../../apps/maintenance/tests/test_signal_items.py) | 1 | 1 |
| SIG26 | [test_partial_trust](../../../apps/maintenance/tests/test_signal_items.py) | 1 | 1 |
| SIG27 | [test_simulation_never_unlocks](../../../apps/maintenance/tests/test_asset_plan_signals.py) | 1 | 1 |
| SIG28 | [test_frozen_history_and_damage](../../../apps/maintenance/tests/test_asset_plan_signals.py) | 1 | 1 |
| SIG29 | [test_current_asset_only](../../../apps/maintenance/tests/test_signal_report.py) | 1 | 1 |
| SIG30 | [test_candidate_cannot_clear_gaps](../../../apps/maintenance/tests/test_asset_plan_signals.py) | 1 | 1 |
| SIG31 | [test_four_layers](../../../apps/maintenance/tests/test_signal_report.py) | 1 | 1 |
| SIG32 | [test_one_item_many_reasons](../../../apps/maintenance/tests/test_signal_report.py) | 1 | 1 |
| SIG33 | [test_direct_difference_and_unassigned](../../../apps/maintenance/tests/test_signal_report.py) | 1 | 1 |
| SIG34 | [test_uncertain_not_absent](../../../apps/maintenance/tests/test_signal_report.py) | 1 | 1 |
| SIG35 | [test_partial_with_known_conflict](../../../apps/maintenance/tests/test_signal_report.py) | 1 | 1 |
| SIG36 | [test_three_independent_priorities](../../../apps/maintenance/tests/test_signal_report.py) | 1 | 1 |
| SIG37 | [test_no_side_effects](../../../apps/maintenance/tests/test_asset_plan_signals.py) | 1 | 1 |
| SIG38 | [test_constant_query_cost](../../../apps/maintenance/tests/test_asset_plan_signals.py) | 1 | 1 |
| SIG39 | [test_legacy_contract_and_v1](../../../apps/maintenance/tests/test_asset_plan_signals.py) | 1 | 1 |
| SIG40 | [test_no_overrides_or_mutable_state](../../../apps/maintenance/tests/test_asset_plan_signals.py) | 1 | 1 |
| C01 | [test_code_change](../../../apps/maintenance/tests/test_signal_races.py) | 仅限 PostgreSQL | 3 |
| C02 | [test_name_change](../../../apps/maintenance/tests/test_signal_races.py) | 仅限 PostgreSQL | 3 |
| C03 | [test_new_draft](../../../apps/maintenance/tests/test_signal_races.py) | 仅限 PostgreSQL | 3 |
| C04 | [test_judgment_change](../../../apps/maintenance/tests/test_signal_races.py) | 仅限 PostgreSQL | 3 |
| C05 | [test_maintenance_batch](../../../apps/maintenance/tests/test_signal_races.py) | 仅限 PostgreSQL | 3 |
| C06 | [test_inspection_batch](../../../apps/maintenance/tests/test_signal_races.py) | 仅限 PostgreSQL | 3 |
| C07 | [test_manufacturer_branch](../../../apps/maintenance/tests/test_signal_races.py) | 仅限 PostgreSQL | 3 |
| C08 | [test_inspection_exemption](../../../apps/maintenance/tests/test_signal_races.py) | 仅限 PostgreSQL | 3 |
| C09 | [test_current_template](../../../apps/maintenance/tests/test_signal_races.py) | 仅限 PostgreSQL | 3 |
| C10 | [test_submission](../../../apps/maintenance/tests/test_signal_races.py) | 仅限 PostgreSQL | 3 |
| C11 | [test_decision](../../../apps/maintenance/tests/test_signal_races.py) | 仅限 PostgreSQL | 3 |
| C12 | [test_history_only_template](../../../apps/maintenance/tests/test_signal_races.py) | 仅限 PostgreSQL | 3 |
| F1 | [test_rename_then_maintenance](../../../apps/maintenance/tests/test_signal_evidence.py) | 仅限 PostgreSQL | 2 |
| F2 | [test_inspection_then_draft](../../../apps/maintenance/tests/test_signal_evidence.py) | 仅限 PostgreSQL | 2 |
| F3 | [test_observed_aba](../../../apps/maintenance/tests/test_signal_evidence.py) | 仅限 PostgreSQL | 3 |
| F4 | [test_only_simulation_changed](../../../apps/maintenance/tests/test_signal_evidence.py) | 仅限 PostgreSQL | 2 |
| F5 | [test_one_candidate_across_retry](../../../apps/maintenance/tests/test_signal_evidence.py) | 仅限 PostgreSQL | 2 |
| F6 | [test_persistent_damage](../../../apps/maintenance/tests/test_signal_evidence.py) | 1 | 2 |
| F7 | [test_irrelevant_ledger_fields](../../../apps/maintenance/tests/test_signal_evidence.py) | 仅限 PostgreSQL | 3 |
| F8 | [test_reports_stay_detached](../../../apps/maintenance/tests/test_signal_evidence.py) | 1 | 2 |

<details>
<summary>双库跳过明细及原因</summary>

PostgreSQL 仅跳过 `apps.assets.tests.test_controlled_asset_import_apply.ControlledAssetImportGateTests.test_apply_rejects_sqlite_without_bypassing_vendor_guard`，原因是 `SQLite vendor guard coverage`，在 SQLite 通过。

下列为 SQLite 的 287 项跳过，每项均在 PostgreSQL 通过。同一行列出多个测试类时，所列方法在每个类中均跳过。

**Existing PostgreSQL transaction**　2 项

- `apps.maintenance.tests.test_signal_evidence.OuterStableEvidence` 跳过 `test_persistent_damage`、`test_reports_stay_detached`

**PostgreSQL concurrency**　14 项

- `apps.maintenance.tests.test_asset_plan_selection_races.SelectionRaces` 跳过 `test_comparison_replaced_before_final_check`、`test_selected_replaced_before_final_check`
- `apps.maintenance.tests.test_catalog_adjudication_races.AdjudicationRaces` 跳过 `test_finding_vs_engineering`、`test_first_approval_race`、`test_opposite_findings`
- `apps.maintenance.tests.test_catalog_reviews.ConcurrentReviewTests` 跳过 `test_competing_business_decisions`、`test_concurrent_workers_bound_database_waits`、`test_double_submission`
- `apps.maintenance.tests.test_catalog_versions.ConcurrentRegistrationTests` 跳过 `test_concurrent_registration`
- `apps.maintenance.tests.test_template_review_races.TemplateReviewRaces` 跳过 `test_approve_vs_reject`、`test_duplicate_approval`、`test_submit_vs_edit`
- `apps.maintenance.tests.test_template_version_races.TemplateRevisionRaces` 跳过 `test_different_content`、`test_same_content`

**PostgreSQL concurrency coverage**　3 项

- `apps.assets.tests.test_controlled_asset_import_postgresql.ControlledAssetImportPostgreSQLTests` 跳过 `test_concurrent_same_plan_serializes_to_one_commit`、`test_real_apply_command_commits_synthetic_plan`、`test_unrelated_writer_waits_for_import_lock_then_succeeds`

**PostgreSQL concurrent calendar preflight**　9 项

- `apps.maintenance.tests.test_calendar_races.CalendarRaces`、`apps.maintenance.tests.test_calendar_races.ManualCalendarRaces`、`apps.maintenance.tests.test_calendar_races.OuterCalendarRaces` 跳过 `test_current_template_changes`、`test_new_draft`、`test_transaction_views`

**PostgreSQL concurrent commits**　61 项

- `apps.maintenance.tests.test_activation_races.GapRaces`、`apps.maintenance.tests.test_activation_races.ManualGapRaces`、`apps.maintenance.tests.test_activation_races.OuterGapRaces` 跳过 `test_decision`、`test_draft`、`test_edit`、`test_removed_template`、`test_submit`
- `apps.maintenance.tests.test_inspection_races.InspectionRaceTests` 跳过 `test_different_roles`、`test_draft_first`、`test_enclosing_transaction`、`test_replacement_first`、`test_same_number`、`test_snapshot`、`test_stale_writer`
- `apps.maintenance.tests.test_legacy_races.OuterTransactionTests` 跳过 `test_business_approval`、`test_change_code`、`test_configuration`、`test_exemption`、`test_first_draft`、`test_inspection`、`test_manual_transaction`、`test_new_code`、`test_replacement`、`test_resubmission`、`test_review`
- `apps.maintenance.tests.test_legacy_races.SnapshotTests` 跳过 `test_business_approval`、`test_change_code`、`test_configuration`、`test_exemption`、`test_first_draft`、`test_inspection`、`test_new_code`、`test_replacement`、`test_resubmission`、`test_review`
- `apps.maintenance.tests.test_readiness_races.ConcurrentReadTests` 跳过 `test_configuration`、`test_exemption`、`test_manual_transaction_keeps_ownership`、`test_new_selection_during_first_read`、`test_outer_read_committed_retries`、`test_repeatable_read`、`test_replacement`、`test_review`
- `apps.maintenance.tests.test_simulation_read_races.OuterReadRaces`、`apps.maintenance.tests.test_simulation_read_races.ReadRaces` 跳过 `test_decision`、`test_new_selection`、`test_removed_template`、`test_rename`、`test_submit`

**PostgreSQL concurrent document reads**　33 项

- `apps.maintenance.tests.test_document_races.DocumentRaces`、`apps.maintenance.tests.test_document_races.ManualDocumentRaces`、`apps.maintenance.tests.test_document_races.OuterDocumentRaces` 跳过 `test_decision`、`test_draft`、`test_exemption`、`test_f5_only_manufacturer_changes`、`test_f5_only_model_changes`、`test_inspection_batch`、`test_ledger`、`test_maintenance_batch`、`test_only_submission_changes`、`test_review`、`test_template`

**PostgreSQL concurrent roster preflight**　12 项

- `apps.maintenance.tests.test_roster_races.ManualRosterRaces`、`apps.maintenance.tests.test_roster_races.OuterRosterRaces`、`apps.maintenance.tests.test_roster_races.RosterRaces` 跳过 `test_configuration`、`test_draft`、`test_submission`、`test_template`

**PostgreSQL concurrent signal reads**　79 项

- `apps.maintenance.tests.test_signal_evidence.ManualSignalEvidence`、`apps.maintenance.tests.test_signal_evidence.OuterSignalEvidence` 跳过 `test_inspection_recovers`、`test_inspection_then_draft`、`test_irrelevant_ledger_fields`、`test_observed_aba`、`test_one_candidate_across_retry`、`test_only_checked`、`test_only_returned`、`test_only_simulation_changed`、`test_rename_recovers`、`test_rename_then_maintenance`
- `apps.maintenance.tests.test_signal_evidence.SnapshotSignalEvidence` 跳过 `test_irrelevant_ledger_fields`、`test_observed_aba`
- `apps.maintenance.tests.test_signal_races.ManualSignalRaces`、`apps.maintenance.tests.test_signal_races.OuterSignalRaces`、`apps.maintenance.tests.test_signal_races.SignalRaces` 跳过 `test_code_change`、`test_current_template`、`test_decision`、`test_decision_returned`、`test_history_only_template`、`test_inspection_batch`、`test_inspection_exemption`、`test_inspection_exemption_corrected`、`test_judgment_change`、`test_judgment_change_reconfirm`、`test_judgment_change_retains_other`、`test_maintenance_batch`、`test_manufacturer_branch`、`test_manufacturer_branch_shift`、`test_name_change`、`test_new_draft`、`test_new_draft_configured`、`test_new_draft_removes_signal`、`test_submission`

**PostgreSQL constraint identity**　1 项

- `apps.assets.tests.test_asset_approval_import_run.AssetApprovalImportRunImmutabilityTests` 跳过 `test_raw_inserts_hit_the_named_constraints_not_a_missing_timestamp`

**PostgreSQL interleaved commits**　12 项

- `apps.maintenance.tests.test_document_races.ManualDocumentABA`、`apps.maintenance.tests.test_document_races.OuterDocumentABA` 跳过 `test_f5_manufacturer_recovers`、`test_f5_manufacturer_repeats`、`test_f5_manufacturer_then_submission`、`test_f5_model_recovers`、`test_f5_model_repeats`、`test_f5_model_then_submission`

**PostgreSQL row locking**　1 项

- `apps.assets.tests.test_views.ConcurrentAssetEditTests` 跳过 `test_only_one_editor_can_commit_the_same_version`

**PostgreSQL row locks**　55 项

- `apps.maintenance.tests.test_asset_plan_applicability_races.ApplicabilityRaceTests` 跳过 `test_approval_wins_before_review`、`test_concurrent_different_items_share_one_revision`、`test_concurrent_first_reviews`、`test_new_draft_first_rejects_old_review`、`test_review_first_stays_on_previous_draft`、`test_review_wins_before_approval`
- `apps.maintenance.tests.test_asset_plan_draft_races.DraftRaceTests` 跳过 `test_approval_wins_before_save`、`test_concurrent_first_saves`、`test_concurrent_revisions`、`test_opposite_template_orders_on_separate_assets`、`test_removed_template_is_locked_until_revision_commit`、`test_save_wins_before_approval`
- `apps.maintenance.tests.test_exemption_races.RaceTests` 跳过 `test_account_deleted_before_lock`、`test_approval_after_record`、`test_approval_race`、`test_correct_withdraw`、`test_draft_after_record`、`test_draft_race`、`test_first_save`、`test_maintenance_after_record`、`test_maintenance_race`、`test_operator_after_record`、`test_operator_race`
- `apps.maintenance.tests.test_simulation_write_races.DecisionRaces` 跳过 `test_checked_first`、`test_decision_race`、`test_disable_after_checked`、`test_disable_after_return`、`test_disable_before_checked`、`test_disable_before_return`、`test_replace_first`
- `apps.maintenance.tests.test_simulation_write_races.SubmitRaces` 跳过 `test_disable_after`、`test_disable_first`、`test_editor_waits_draft`、`test_editor_waits_exemption`、`test_editor_waits_inspection`、`test_editor_waits_maintenance`、`test_editor_waits_review`、`test_replace_after`、`test_replace_first`、`test_submit_waits_draft`、`test_submit_waits_exemption`、`test_submit_waits_inspection`、`test_submit_waits_maintenance`、`test_submit_waits_review`、`test_two_submitters`
- `apps.maintenance.tests.test_trigger_races.TriggerRaceTests` 跳过 `test_disable_actor_race`、`test_disable_after_save`、`test_disjoint_items_share_counter`、`test_new_draft_after_save`、`test_new_draft_race`、`test_read_during_commit`、`test_review_after_save`、`test_review_race`、`test_template_approval_after_save`、`test_template_approval_race`

**PostgreSQL snapshot settings**　1 项

- `apps.maintenance.tests.test_activation_consistency.TransactionTests` 跳过 `test_standalone_postgres`

**PostgreSQL transaction coverage**　4 项

- `apps.assets.tests.test_controlled_asset_import_apply.ControlledAssetImportTransactionTests` 跳过 `test_apply_creates_exact_assets_snapshots_and_run`、`test_apply_rejects_an_outer_transaction`、`test_apply_rolls_back_at_each_write_boundary`、`test_object_preparation_does_not_query_the_default_alias`

</details>

### 验收边界

本次保留本地分支 `codex/task12-phase-twenty` 和独立工作树，等待用户验收。未推送或合并。只读结果不能代替设备与信号关系、来源、技术含义、触发及复位依据的现场核实。候选相符不消除正式待核，不产生审批、生效、调度或派工资格。读取保护沿用只追加、版本单调和调用方事务可见性前提。特权绕过保护且在读取未观察到时已恢复的历史篡改不在保证范围内。
