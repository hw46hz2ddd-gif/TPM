# Task 12 第二十一阶段 · 设备计划多类候选资料联合只读预检 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让工程师一次查看一台设备当前稿对 0～4 类候选资料的需求、各项证据、交叉问题和仍须现场核实的正式缺口。

**Architecture:** 采用架构 A。先按值固定候选，再根据是否提交厂家资料选一条既有一致性读取路径。各专项共享同一份正式报告，班表复用日历覆盖，联合层在内存按稿内明细汇总，完整保留专项和历史。

**Tech Stack:** Python 3.12、Django 5.2、Django TestCase / TransactionTestCase、内存 SQLite、隔离 PostgreSQL 16、现有 openpyxl 合成目录、zsh。

**Spec:** [正式设计](../specs/2026-12-22-joint-plan-candidate-preflight-design.md) `f54f12a` 全文及第 12 节五项补充细则已批准，见 `03e2413`。执行前通读两份文档和 [AGENTS.md](../../../AGENTS.md)、[CONTEXT.md](../../../CONTEXT.md)、[STATUS.md](../../../STATUS.md)。2026-12-22（纽约）用户已批准 `bb9664d` 并选择方案 A，逐项实施和独立审查，暂不推送或合并。

## Global Constraints

- 限内部查询，设备 UUID 必填，只看最新稿。无写入、页面、外部 API、生产依赖、表、迁移、权限、审计、上传、绑定、人工消项、选版或历史轮次参数。
- 省略或 `None` 表示未交。有效空集、坏表头、缺目标行均算已交。外层错误先抛 `TypeError`，非法或不存在的设备沿用 `asset_not_found`，数据库异常原样传播。失败无半份报告。
- 日历、班表、厂家、信号固定此顺序，分别保留标识、版本、来源、原始引用、表名、原行号、从 1 起的位置及嵌套成员。原文只去首尾空白，设备编号和 Task ID 分别复用 `normalize_asset_code` 和 `task_key`，不比较版本高低、不跨行补值。
- 使用 [现有一致性协议](../../../apps/maintenance/activation_consistency.py)，全报告最多两次完整尝试。零资料也读正式缺口，提交任何厂家清单才读台账。日历只准备和分析一次，不串调四个查库入口。
- 原专项及五个既有入口、通用设备身份、格式 1 快照均不改。当前、原稿参考、历史分开。只有已证实的字段可用于判断，未知保留 `None` 和范围，设备级动作不算明细，五层不相加。
- 不接 MES、外部文件、网络、业务日志或持久缓存，不执行链接、公式、触发及复位，不计算到期、宽限、双触发先后，不自动顺延、调度、通知或生成工单。始终明示“仅供资料核对，正式依据仍须现场核实，未批准、未生效、不可派工”。
- 仅合成数据。沿用当前独立分支 `codex/task12-phase-twenty-one`，不改主工作区或既有未提交内容。仅做任务范围内本地提交，推送、PR、合并另行授权。

## Review Focus

- X1 同一行对象被放在列表两个位置，保留两份位置，修改共享对象不能追改证据。
- X2 无稿且厂家清单表头无效，仍按已交走台账路径一次，建稿动作及质量诊断都可见。
- X3 自然日休息、跨夜目标班次已定位但归属依据缺失，只核实有证据的自然日，不编造归属日。
- X4 多种问题同顺位且原行号逆序，展示按资料类、专项顺位和输入位置稳定排序，不暗示权威。
- X5 在外层事务收到设备错误后继续使用调用方连接，调用方先前的未提交改动仍由其自行处置。

---

## 文件和依赖

以下路径均相对 `apps/maintenance/`。每项新增右列测试，左列为唯一新增产品模块或测试辅助文件。原有模块均只读。任务 1、2 独立，3 依赖 1 和 2 的样本，4–9 顺序组装，10–12 验证同一入口。

| 任务 | 新文件和责任 | 验证文件 |
|---|---|---|
| 1 | `joint_input.py` 固定四类输入，`tests/joint_fixtures.py` 合成资料 | `tests/test_joint_input.py` |
| 2 | `joint_scope.py` 从当前稿取需求，`tests/joint_plan_fixtures.py` 合成计划 | `tests/test_joint_scope.py` |
| 3 | `joint_sources.py` 选择一次读取，内存组装专项 | `tests/test_joint_sources.py` |
| 4 | `joint_evidence.py` 保存专项事实和进度 | `tests/test_joint_evidence.py` |
| 5 | `joint_cross.py` 两日、时区及厂家底层交叉核对 | `tests/test_joint_cross.py` |
| 6 | `joint_items.py` 单项主因及去重 | `tests/test_joint_items.py` |
| 7 | `joint_summary.py` 六档清单质量、五层对账和补正索引 | `tests/test_joint_summary.py` |
| 8 | `joint_report.py` 三层结论合成完整报告 | `tests/test_joint_report.py` |
| 9 | `asset_plan_candidates.py` 内部唯一入口 | `tests/test_asset_plan_candidates.py` |
| 10 | 复用 [事务观测](../../../apps/maintenance/tests/test_signal_transactions.py)，不另建产品文件 | `tests/test_joint_transactions.py` |
| 11 | `tests/joint_race_fixtures.py` 两连接观察及真实提交 | `tests/test_joint_races.py` |
| 12 | 复用任务 11 的观测器，改变提交落点 | `tests/test_joint_retries.py` |

## 执行约定

在本工作树根目录执行。先确认分支、计划获批准的提交及干净状态。每个新测试文件用表中唯一方法名，行内为 Python 核心断言。每次只写一行对应的行为，变体用 `subTest` 或相互隔离的方法。任务 1–9 按行循环 Step 1–4，全部通过后才做 Step 5 和本项审查。表中局部量直接从真实返回值、原始记录或观测器提取，期望取自设计常量及独立构造的对照，禁止调用被测分类逻辑计算期望。例如 `p21_tests joint_input.JointInputTests.test_reject_invalid_envelopes_before_io` 只跑任务 1 首例，测试类按模块名转为 PascalCase 加 Tests，另有指定时从其规定。首次缺模块时在测试方法内先用 `assert find_spec("apps.maintenance.joint_input") is not None` 等对应路径断言，随后改为真实行为断言，不能以导入、夹具或环境失败充数。既有行为直绿时记作回归保护，不制造失败。

```sh
export PY=/Users/louiswang/Maintenance/TPM/.venv/bin/python DEBUG=true PYTHONDONTWRITEBYTECODE=1
p21_tests() {
  local part
  local -a labels
  labels=()
  for part in "$@"; do labels+=("apps.maintenance.tests.test_${part}"); done
  "$PY" manage.py test --settings=config.test_settings -v 2 "${labels[@]}"
}
p21_commit() {
  local message="$1" file
  shift
  local -a files
  files=()
  for file in "$@"; do files+=("apps/maintenance/$file"); done
  git add -- "${files[@]}" && git diff --cached --check -- "${files[@]}" &&
    git commit -m "$message" -- "${files[@]}"
}
git status -sb
./scripts/codex-check && p21_tests activation_service asset_plan_calendar asset_plan_roster asset_plan_documents asset_plan_signals activation_current roster_calendar calendar_items document_compare signal_compare
```

以上命令应显示自检 PASS，10 个既有模块 79 项 OK。获准实施后，在计划提交上开始任务 1 前，用 `P21_BASE=$(mktemp -d /private/tmp/tpm-p21-baseline.XXXXXXXX) && p21_tests > "$P21_BASE/sqlite.log" 2>&1` 保存旧套件完整名称、结果及跳过原因，记录 P21_BASE 供最终验收使用。预期 1,533 项中 1,246 通过、287 跳过。`p21_tests` 无参数即 SQLite 全量。任务 10 前按文末准备私有库，在同一 zsh 会话使用 `p21_pg_tests`。读取并发和重试按相同方法名区分模式，在日志中保留变体明细。任务 10–12 按行先在 Step 1 写观察断言和必要的测试探针，在 Step 2 用可控反例确认观察能力，Step 3 接入真实事务，Step 4 在真实服务上验证，最后再做 Step 5。若暴露缺陷，在所属联合模块用最小红例复现、修复、复跑并单独提交。涉及改变既有业务契约时停在失败证据处审定。

**断言记法。** 类别值用 `calendar, roster, documents, signals`，局部常量 `D, B, W, S` 依次指这四个字符串，`ALL = (D,B,W,S)`。`A` 为第 7 节设备，M01 等为测试中根据当前稿查得的整数主键，原 Task ID 用引号。`jan(n)` 和 `at(n,hour)` 复用已有日期夹具。`k` 为单个需求，`i` 为单条明细，`r` 为联合报告，`g` 为正式报告。所有业务输出类使用不可变数据类，集合按稳定顺序输出元组，含可空字段的地方同时给原因。数字顺位与设计第 6 节一一对应，报告同时给出原中文标题。

### Task 1: 四类输入只固定一次

**Files:**
- Create: `apps/maintenance/joint_input.py`、`apps/maintenance/tests/joint_fixtures.py`
- Test: `apps/maintenance/tests/test_joint_input.py`

**Interfaces:**
- Consumes: `prepare(candidate: Candidate) -> Prepared`、`prepare_roster(roster: Roster) -> PreparedRoster`、`prepare_documents(candidate: DocumentList) -> Prepared`、`prepare_signals(candidate: SignalList) -> Prepared`，分别来自四个 `*_input.py`。各 Prepared 用模块限定。
- Produces: `joint_input.prepare_candidates(*, calendar: Candidate | None = None, roster: Roster | None = None, documents: DocumentList | None = None, signals: SignalList | None = None) -> Inputs`。`Inputs(calendar, roster, documents, signals)` 对应四个准备结果或 None。测试用 `tests/joint_fixtures.py` 的 `candidates() -> dict[str, object]` 每次新建四份第 7 节样本。

- [x] **Step 1 · 逐例写失败测试。** 用 SimpleTestCase。构造 `CAL-2027/V3`（9–12 日，工作、休息、工作、工作两条，均非调休）、`ROSTER-01/V5`（10–11 日，10 日 22 时至 11 日 06 时 A 班归开班日，其他班分段无缝补齐）、`DOC-01/V2`（甲公司 D/V3/12、完整只列 Y）、`SIG-01/V7`（A、M02、轴承温度、T1、高温报警、人工复位）。来源依次人事、生产、设备工程、自动化部门。两个时区均 Asia/Shanghai。

| 组 | 测试方法 | 输入及附加核对 | 核心断言 |
|---|---|---|---|
| J04 | `test_reject_invalid_envelopes_before_io` | 各类多版、错容器、rows 为 None 或集合，含仅末类错误。在任务 9 对公开入口再测，捕获异常及业务 SQL | `assert type(exc) is TypeError and sql == []` |
| J07 | `test_keep_independent_versions` | 四来源、同版、V01/V1，再换一版并省略信号，分别比较四表头与原值 | `assert versions == ("V01","V1","V1","V01") and again.signals is None and sources == supplied` |
| J08 | `test_keep_member_provenance` | 跨表同行号、文件版和清单版不同、原引用与采集点不同，第二行第二个机型异常。保留各表原字段 | `assert (list_version,file_version,bad_member) == ("V2","V3",(2,2)) and raw_fields == supplied` |
| X1 | `test_freeze_aliased_rows` | 同一厂家行放两次，固定后改原机型列表、清空原行集 | `assert [(x.position,x.models) for x in fixed.documents.rows] == [(1,("Y",)),(2,("Y",))]` |

- [x] **Step 2 · 确认红灯。** `p21_tests joint_input`。预期缺少 `prepare_candidates` 或类别、位置及副本断言失败。
- [x] **Step 3 · 最小实现。** 在 `joint_input.py` 按接口调用各准备器，严格以 `is not None` 判定。保留原安全复制诊断，不在此处执行 ORM、跨表校验或二次清洗。调用方在全部复制完毕前保持输入稳定。
- [x] **Step 4 · 回归。** `p21_tests joint_input`，本项及所列依赖全绿，零失败、零错误。
- [x] **Step 5 · 本地提交。** `p21_commit "Freeze optional plan candidate inputs before reading business evidence" joint_input.py tests/joint_fixtures.py tests/test_joint_input.py`。

### Task 2: 明细范围和实际需求

**Files:**
- Create: `apps/maintenance/joint_scope.py`、`apps/maintenance/tests/joint_plan_fixtures.py`
- Test: `apps/maintenance/tests/test_joint_scope.py`

**Interfaces:**
- Consumes: `GapReport.current: Current`、`Current.rows`、`gaps`、`problems`、`replacements`、`reference`，见 [当前范围](../../../apps/maintenance/activation_current.py) 及 [缺口](../../../apps/maintenance/activation_items.py)。
- Produces: `joint_scope.select_requirements(current: Current) -> Scope`。`Scope(rows, status, known, total, device, reference)` 的 rows 是 `Requirement(row: ReadinessRow, kinds: tuple[str,...], pending: bool, state: str, gaps: tuple[Gap,...])` 元组。known 为已知需求小计，total 为可证总数，均允许 None。`JointPlanFixture.device_a() -> None` 建第 2 稿并记录各明细主键。

- [x] **Step 1 · 逐例写失败测试。** 沿用 [SignalPlanFixture 的目录和发布方式](../../../apps/maintenance/tests/signal_plan_fixtures.py) 在 SimulationFixture 子类追加 M01（Weekly）、M02/M03/M04（Other 维护）、O01（Other 点检）。保留父类初始目录行。第 2 稿只选新增的五项，使用 `publish`、`save`、`applicable`、`maintain` 和 `inspect_save` 建立适用状态及配置，按设计第 7 节设置批次及时间，型号 X、制造商甲公司。M04 采用 `rule='runtime', unit='hours', threshold=500, baseline=0, sampled_at=at(9,10), source='表计'`。无稿用独立新设备，其他变体单独建合法稿。下表 external 按原 `Gap.kind` 逐项计数。

| 组 | 测试方法 | 输入及附加核对 | 核心断言 |
|---|---|---|---|
| J09 | `test_verified_no_draft` | 设备无稿，原建稿动作保留，任务 8 再核清单质量 | `assert (scope.status,scope.known,scope.total,g.current.counts) == ("no_draft",None,None,(1,None,None))` |
| J10 | `test_calendar_roles` | 日历维护及日历点检各一，任务 3 核对仅维护可有顺延参考 | `assert kinds == [(D,),(D,)] and external == [1,1]` |
| J11 | `test_shift_roles` | 每班维护与点检，schedule 和 overnight 合入同一需求 | `assert kinds == [(D,B),(D,B)] and external == [3,3]` |
| J12 | `test_shared_signal_roles` | 维护与点检共用信号且规则不同 | `assert kinds == [(S,),(S,)] and len(set(item_ids)) == 2` |
| J13 | `test_manufacturer_variants` | 厂家底层依次日历、每班、状态 | `assert kinds == [(D,W),(D,B,W),(W,S)] and external == [2,4,2]` |
| J14 | `test_runtime_and_dual` | 纯运行量和双触发维护，点检仍拒绝这两种配置 | `assert kinds == [(),(D,)] and external == [3,4] and rejected == 2` |
| J15 | `test_exclusion_and_exemption` | 部分或全部排除、仅点检、维护豁免有效及缺失。仅点检每班时只算点检，缺豁免只多一个设备动作 | `assert excluded_needs == 0 and inspection_needs == 2 and device_counts == (0,1)` |
| J16 | `test_unknown_branch` | 一项日历已知，另一项适用性未定或 Other 未选规则 | `assert (scope.known,scope.total,unknown.pending) == (1,None,True) and not unknown.kinds` |
| J17 | `test_pending_manufacturer_base` | 仅厂家未选底层，文件相符。任务 8 核对整体 5 | `assert (req.kinds,req.pending,scope.known,scope.total) == ((W,),True,1,None)` |

- [x] **Step 2 · 确认红灯。** `p21_tests joint_scope`。预期失去待定厂家或每班被重复计数。先核第 2 稿实际正式数为 `(0,12,5)`。
- [x] **Step 3 · 最小实现。** 在 `joint_scope.py` 以 `row.item.plan_item_id` 关联当前可信外部码，calendar→D、schedule/overnight→B、document→W、signal→S。用 `judgment`、缺 `rule` 或 `underlying` 识别待定，依据实际证据判断未知部分能否新增需求。按第 3 节区分 `required, none, excluded, pending, unverified` 行状态，待选底层同时置 pending。范围状态用 `known, pending, partial, no_draft, damaged, reselect`，重选或无法建立范围时不生成匹配行。设备级 gap 单列，能证的零保留，未知不补零。
- [x] **Step 4 · 回归。** `p21_tests joint_scope activation_current`，本项及所列依赖全绿，零失败、零错误。
- [x] **Step 5 · 本地提交。** `p21_commit "Derive candidate requirements from trusted draft items and formal gaps" joint_scope.py tests/joint_plan_fixtures.py tests/test_joint_scope.py`。

### Task 3: 一次读取和四份原生报告

**Files:**
- Create: `apps/maintenance/joint_sources.py`
- Test: `apps/maintenance/tests/test_joint_sources.py`

**Interfaces:**
- Consumes: 任务 1 的 Inputs，`read_plan_activation_gaps(asset_id: UUID) -> GapReport` 或 `consistent_document_source(asset_id: UUID) -> tuple[GapReport, Ledger]`。读取后的输入只传给 [日历](../../../apps/maintenance/calendar_report.py)、[班表](../../../apps/maintenance/roster_report.py)、[厂家](../../../apps/maintenance/document_report.py)、[信号](../../../apps/maintenance/signal_report.py) 构建器。
- Produces: `joint_sources.read_sources(asset_id: UUID, inputs: Inputs) -> Sources`，`Sources(gaps: GapReport, ledger: Ledger | None)`。`joint_sources.build_sections(inputs: Inputs, src: Sources) -> Sections`，字段 calendar、roster、documents、signals 分别为 CalendarReport、RosterReport、DocumentReport、SignalReport 或 None。

- [x] **Step 1 · 逐例写失败测试。** 用 wraps 统计两个读取入口、四准备器、`calendar_report.summarize`、四构建器。读后构建全过程 `assertNumQueries(0)`。分别核对 J10 的维护与点检参考、以及以下变体。counts 依次为缺口入口、厂家入口次数。

| 组 | 测试方法 | 输入及附加核对 | 核心断言 |
|---|---|---|---|
| J05 | `test_empty_is_provided` | 未交、四个合法空表、非空无目标行。空日历全期缺日、空班表全期空档、空厂家无页、空信号已查无记录 | `assert absent is None and full_missing and full_gap and not pages and (empty_rank,other_asset_rank) == (10,10)` |
| J06 | `test_bad_headers_keep_diagnostics` | 每类坏表头加空或坏行。信号另加可信冲突，其他三类有效 | `assert not header.valid and conflicts and signal.rank == 1 and other_sections == controls` |
| J19 | `test_calendar_without_roster` | 每班只交日历，11 日自然日，保留维护日历参考边界 | `assert first.day.day == jan(11) and shift_line.hint is None and sections.roster is None` |
| J20 | `test_roster_without_calendar` | 每班只交班表，保留 10 日归属，不生成日历 | `assert line.match.day == jan(10) and line.days.state == "not_provided" and sections.calendar is None` |
| X2 | `test_bad_documents_without_draft` | 无稿提交空且坏表头的厂家清单，对照仅省略厂家 | `assert counts == (0,1) and absent_counts == (1,0) and src.gaps.current.gaps[0].code == "create_draft" and not header.valid` |

- [x] **Step 2 · 确认红灯。** `p21_tests joint_sources`。预期读取分流、重复查库或日历覆盖对象身份断言失败。
- [x] **Step 3 · 最小实现。** 在 `joint_sources.py` 实现两接口。无厂家只读 gaps，有厂家取一致 pair。按已交调用 `build_calendar_report(inputs.calendar, src.gaps)`，`build_roster_report(analyze_roster(inputs.roster), src.gaps, calendar.coverage if calendar is not None else None)`，`build_document_report(analyze_pages(inputs.documents), src.gaps, src.ledger)`，`build_signal_report(build_catalog(inputs.signals), src.gaps)`。检查传入的同一 gaps、coverage 的对象身份及每个已交构建器恰一次。
- [x] **Step 4 · 回归。** `p21_tests joint_input joint_scope joint_sources`，本项及所列依赖全绿，零失败、零错误。
- [x] **Step 5 · 本地提交。** `p21_commit "Share one consistent plan read and calendar coverage across candidate reports" joint_sources.py tests/test_joint_sources.py`。

### Task 4: 提供、进度、结论三列独立

**Files:**
- Create: `apps/maintenance/joint_evidence.py`
- Test: `apps/maintenance/tests/test_joint_evidence.py`

**Interfaces:**
- Consumes: `Scope.rows` 和 `Sections`。按 `TrialLine.item.gap`、`roster_report.Line.item.schedule`、`document_compare.Line.item.gap`、`SignalResult.item.gap` 的 item_id 对齐。保留各自完整对象，不解析提示文字。
- Produces: `joint_evidence.collect_checks(scope: Scope, sections: Sections) -> tuple[Check,...]`。`Check(item_id, kind, provided, progress, native, issues, blockers)` 每个已知需求一条，未交为 `provided=False, progress="na", native=None`。progress 取 `na, done, partial, blocked`。`Issue(item_id, kinds, code, cause, target, positions, native_order, advice)` 的 cause 为 1–7，target 为日期、表对或 None。位置按类别保留，原值和成员位置回到 native。

- [x] **Step 1 · 逐例写失败测试。** 验证所有诊断、双方值、定位、问题依据和建议。`W` 的计划型号、台账型号及制造商分开核实，`S` 按任务归属逐字段判断。J44 的向量为 (已交, 进度, 首因或 None)，在任务 8 再测全部九项判例。

| 组 | 测试方法 | 输入及附加核对 | 核心断言 |
|---|---|---|---|
| J18 | `test_keep_needs_on_missing_fields` | 待重确认、缺定位、缺内容、无编号、缺型号各变一处。原需求不删，旧参数不作判断 | `assert all(x.kinds == (W,S) for x in requirements) and not stale_matches and missing == formal_missing` |
| J29 | `test_both_sides_match` | D/V3/12 支持 X，当前任务信号精确相符 | `assert (doc.primary,signal.rank,external) == ("match",13,2)` |
| J30 | `test_strict_condition_and_reset` | 首尾空白相符，内部空白、大小写、标点、全半角、单位、前导零各异。分别改触发或复位 | `assert doc.primary == "match" and changed == {field} and (diff.plan,diff.candidate) == originals` |
| J31 | `test_exclude_register_model` | 仅台账型号被明确排除，另验计划与台账同为 X 且声明排除 X | `assert "ledger" in excluded_sides and signal.rank == 13 and W in req.kinds` |
| J32 | `test_page_identity_and_claims` | 分别改文件版、012 对 12、部分声明、制造商歧义。不同页不补值 | `assert all(x.primary != "match" for x in lines) and ambiguous.primary == "ambiguous" and not borrowed` |
| J33 | `test_two_real_problems` | 文件未命中与本任务信号冲突。去重仅统计这两项原问题，无第三种来源 | `assert doc.primary == "absent" and signal.rank == 2 and issue_kinds == {(W,),(S,)}` |
| J34 | `test_single_side_still_compares` | 仅厂家或仅信号，交换保留独立可证差异 | `assert (present.provided,absent.provided,absent.progress,absent.native) == (True,False,"na",None) and present.issues` |
| J35 | `test_ownership_is_not_ambiguity` | 明确行、未标、无效 ID、残缺冲突及并存。单独唯一未标相符，另测明确相符和可信字段冲突 | `assert (untagged.rank,causes,direct.rank,conflict.rank) == (12,(7,),13,2) and not ambiguous` |
| J36 | `test_technical_text_is_inert` | 原文、摘要、引用和备注含链接、条件及公式，原样保留且不改结构化比较 | `assert shown == original and actions == [] and decisions == control` |
| J44 | `test_separate_supply_progress_and_result` | 空信号、坏表头、仅一侧型号、复位不同、计划缺复位、缺复位叠加坏表头 | `assert vectors == [(True,"done",6),(True,"blocked",None),(True,"partial",7),(True,"done",2),(True,"partial",7),(True,"blocked",None)]` |

- [x] **Step 2 · 确认红灯。** `p21_tests joint_evidence`。预期空清单被归成未交、失效证据被定性或唯一未标被误算冲突的断言失败。
- [x] **Step 3 · 最小实现。** 在 `joint_evidence.py` 按第 3.2、6.2、6.4 节从实际完成的动作取进度。检查阻断码后再按可信字段逐项映射。信号逐条按 Finding.rank 映射，必要时按结果 rank 补充无 finding 的事实。2→①、3/11→②、4→③、5→④、9/10→⑥、6/7/12→⑦，8 保留差异线索及定位事实，仅有相近记录而无目标时按缺对应依据⑥提示核实，不擅定设备接线，1 不拿表内信息定性，13 保留相符。厂家保留所有 findings，歧义不代选。只取可独立证实的原因，保留“其他型号冲突”等原有不影响目标的提示。日历和班表独立使用首期、引用、覆盖、匹配和归属事实。有效查找落空算完成，单纯表头、重确认或越界阻断不得报未找到。
- [x] **Step 4 · 回归。** `p21_tests joint_evidence document_compare signal_compare calendar_items`，本项及所列依赖全绿，零失败、零错误。
- [x] **Step 5 · 本地提交。** `p21_commit "Distinguish candidate supply and progress from specialist findings" joint_evidence.py tests/test_joint_evidence.py`。

### Task 5: 按可信证据分别核对交叉问题

**Files:**
- Create: `apps/maintenance/joint_cross.py`
- Test: `apps/maintenance/tests/test_joint_cross.py`

**Interfaces:**
- Consumes: `Requirement` 和同一明细的 `tuple[Check,...]`，特别是 [班表匹配](../../../apps/maintenance/roster_report.py) 的 `match.facts`、`match.day`、[两日对照](../../../apps/maintenance/roster_calendar.py) 的 `days.natural, days.attributed, days.reasons`。
- Produces: `joint_cross.compare_related(req: Requirement, checks: tuple[Check,...]) -> Cross`。`Cross(days, links, blockers, issues)` 保存原 Comparison 或 None、厂家与底层需求关联、交叉受阻原因、归回单类或属于组合的 Issue。交叉核对不增需求。

- [x] **Step 1 · 逐例写失败测试。** 只变一个证据，先核原专项，再核联合归类。日期取本地日，rests 为逐项 `rest_on_shift` 的日期，pair_count 只统计须两份资料才能认定的问题。

| 组 | 测试方法 | 输入及附加核对 | 核心断言 |
|---|---|---|---|
| J21 | `test_independent_ranges` | 年历与季度班表，首期在两者内、仅日历内、两者外。对照仅归属越界和声明内缺日 | `assert in_range == [(True,True),(True,False),(False,False)] and attributed_states == ["outside","missing"]` |
| J22 | `test_trust_each_reference` | 未填、C1 对 C01、无效表头、待重确认旧引用。保留各原值、独立查班及原阻断 | `assert mismatches == [False,True,False,False] and independent_match.day == jan(10)` |
| J23 | `test_different_iana_names` | 两表头有效，Asia/Shanghai 和 Asia/Singapore 同偏移，独立查班仍有效 | `assert "zone_mismatch" in days.reasons and days.natural is days.attributed is None and pair_count == 1` |
| J24 | `test_each_night_date` | 11 日自然日、10 日归属，分别工作、休息、调休或只缺一日，不互借。归属未定保留自然日 | `assert (natural.day,attributed.day) == (jan(11),jan(10)) and day_values == expected_rows and not borrowed` |
| J25 | `test_one_fact_two_uses` | 同日共享证据并保留两个用途。对照两日冲突与两日有效休息，分别核单类日期位置和交叉次数 | `assert same.natural is not None and same.natural is same.attributed and same_rest_count == 1 and (conflict_dates,calendar_types,pairs) == (2,1,(0,2))` |
| J26 | `test_handoff_and_interference` | 交接两侧、重复、重叠、缺跨夜依据、异常可排扰及不可排扰。按命中位置核对 | `assert {"start","end"} <= relations and all(x.day is None for x in uncertain) and clean.day == jan(10)` |
| J27 | `test_only_target_shift_counts` | 休息日有目标、缺目标引用、仅其他班、未交班表。目标包含开始、班中及结束事实 | `assert rest_counts == [1,0,0,0] and other_facts and not selected_other` |
| J28 | `test_zone_conversion_and_bad_days` | 缺日、重复、矛盾、越界、跨区换日、夏令时回拨两偏移、不存在时刻和溢出。逐例核原偏移及阻断 | `assert states == ["missing","duplicate","conflict","outside"] and offsets[0] != offsets[1] and not invented_dates and not false_rests` |
| X3 | `test_natural_rest_without_attribution` | 目标夜班在场但缺归属依据，11 日有效休息 | `assert rests == (jan(11),) and days.attributed is None and blockers` |

- [x] **Step 2 · 确认红灯。** `p21_tests joint_cross`。预期不可信时区被采信、自然日事实被抹去或同一天重复计数。
- [x] **Step 3 · 最小实现。** 在 `joint_cross.py` 实现 `compare_related`。先按第 4.1 节验证每个证据前提。只有两有效表且本项确需两类，时区名不同才单列一次。目标事实来自本项有效班次引用与首期事实，不从旁证代选。只有 `state == 'usable'` 且 `work is False` 和相应目标事实并存才报排班提示。仅归属日越界只留交叉阻断，期内缺日归 D。厂家与已知底层逐项链接，复核第 4.2–4.3 节所有组合，不由资料文字建立新关联。
- [x] **Step 4 · 回归。** `p21_tests joint_cross joint_evidence roster_calendar`，本项及所列依赖全绿，零失败、零错误。
- [x] **Step 5 · 本地提交。** `p21_commit "Check only supported calendar and shift facts for each draft item" joint_cross.py tests/test_joint_cross.py`。

### Task 6: 一项一个主体及全部并存原因

**Files:**
- Create: `apps/maintenance/joint_items.py`
- Test: `apps/maintenance/tests/test_joint_items.py`

**Interfaces:**
- Consumes: 任务 2 的 Scope，任务 4 的 Check 和 Issue，任务 5 的 `compare_related(req, checks) -> Cross`。
- Produces: `joint_items.build_items(scope: Scope, checks: tuple[Check,...]) -> tuple[Item,...]`。`Item(item_id, requirement, checks, cross, rank, cause, issues, missing)` 通过 requirement 回溯原行、配置及正式待办，missing 为未交类别元组。rank 为第 6.2 节 1–5，无已知需求为 None。cause 只用于待澄清。

- [x] **Step 1 · 逐例写失败测试。** 逐项核对第 5.1 节六组信息、四类需求格（需核、已排除或不适用、待判断、无法核实各有依据）、各层索引原位置及建议。四个格按 ALL 顺序根据 requirement 和 checks 投影，另保留单独的待判断标记。以相同问题同类别多位置、一项同时多类问题分别验证。

| 组 | 测试方法 | 输入及附加核对 | 核心断言 |
|---|---|---|---|
| J37 | `test_one_subject_for_three_needs` | 组合 12 的 M03，原资料、三需求、四外部、厂家及排班均可追溯 | `assert (subjects,len(i.checks),external,i.rank,i.cause) == (1,3,4,1,2) and causes == (2,5)` |
| J38 | `test_shared_evidence_distinct_items` | 分别共用页、日期、班次、信号，各取两项，不跨任务合并 | `assert len(items) == len(set(item_ids)) == 2 and shared_positions and tasks == original_tasks` |
| J39 | `test_one_issue_many_positions` | 同项同类三条同源冲突，所有记录位置和建议可追查 | `assert len(conflicts) == 1 and positions == (1,2,3) and affected_ids == {M02}` |
| J40 | `test_two_different_fields` | 同一项触发、复位均不同 | `assert codes == {"condition_difference","reset_difference"} and affected_ids == {M02}` |
| X4 | `test_ties_follow_input_order` | 厂家与信号同为直接差异，两个信号位置原行号为 90、2，同一输入查两次 | `assert ordered_kinds == (W,S) and signal_positions == (1,2) and first == second` |

- [x] **Step 2 · 确认红灯。** `p21_tests joint_items`。预期主体或冲突重复，或某个并存原因被主因覆盖。
- [x] **Step 3 · 最小实现。** 在 `joint_items.py` 实现 `build_items`。按明细、单类、类型聚合，保留全部目标和位置。交叉另含组合与核对对象，未交按明细和类别。按稿内位置、主因 ①冲突 ②不适用或直接差异 ③身份或归属歧义 ④可能干扰 ⑤安排核实 ⑥缺对应依据 ⑦依据不足，再按日、班、厂、信、交叉及专项原顺位、输入位置排序。主分类依次待澄清、未交、有有效动作仍受阻、全阻断、未发现差异。仅有提示不升级。待定厂家只评价已知部分。
- [x] **Step 4 · 回归。** `p21_tests joint_items joint_cross joint_evidence`，本项及所列依赖全绿，零失败、零错误。
- [x] **Step 5 · 本地提交。** `p21_commit "Group findings by draft item and retain all supporting positions" joint_items.py tests/test_joint_items.py`。

### Task 7: 专项质量、五层统计和影响索引

**Files:**
- Create: `apps/maintenance/joint_summary.py`
- Test: `apps/maintenance/tests/test_joint_summary.py`

**Interfaces:**
- Consumes: `Scope`、`Sections`、`tuple[Item,...]` 与 `Current.counts`。质量从原覆盖、记录、组、声明、质量诊断取证，不能从单项差异反推。
- Produces: `joint_summary.summarize_joint(scope: Scope, sections: Sections, items: tuple[Item,...], current: Current) -> Summary`。`Summary(quality, demand, detail, index, formal)` 对应五层。quality 含按 ALL 排序的 ranks、已交类别、问题及提示集合和原统计。demand 含 known、total、required_kinds、supplied、missing、done、partial、blocked。detail 含五类 counts 和单列范围。index 分列单类、交叉、未交、受影响主键及建议，formal 原样保留当前三数。

- [x] **Step 1 · 逐例写失败测试。** 每例断言提供数加未提供数为 4，已知小计可计时等于已交需求加未交需求，已交等于完成加部分加未具备。五类主数和等于有需求的不同明细数。分别用无来源表头、合法空表、任务规则冲突、日历重复日、无害信号重复和单条完整信号固定六档。另将冲突和追溯提示放在同类，断言 `assert problems.intersection(warnings) == {S}`，每个集合内仅计一次。

| 组 | 测试方法 | 输入及附加核对 | 核心断言 |
|---|---|---|---|
| J41 | `test_one_calendar_conflict_four_items` | 同一日冲突影响四项，交叉只引用原问题 | `assert (conflict_days,affected,pair_count) == (1,4,0)` |
| J42 | `test_shared_day_two_items` | 同一休息日和同一目标班次涉及两条明细 | `assert (unique_days,pair_count,affected) == (1,2,2)` |
| J43 | `test_supplied_but_not_required` | 只需信号，仅交其他三类，另测三项缺同一班表 | `assert (provided,demand.supplied,demand.missing) == (3,0,1) and (missing_kinds,missing_requests) == (1,3)` |
| J45 | `test_unrelated_quality_problems` | 其他设备、无关任务和未引用日期异常可排除，仅质量受影响。对照无法排扰及六档质量 | `assert unrelated_affected == 0 and interference_affected == 1 and ranks == (1,2,3,4,5,6)` |
| J46 | `test_reconcile_device_a` | 组合 12，日历仅 12 日重复，补正索引逐项回溯。problems 为厂家、交叉、未交三项计数 | `assert (provided,known,supplied,missing,rows,required,counts,problems,affected_ids,formal) == (3,7,6,1,5,4,(2,1,0,0,1),(1,2,1),{M02,M03,O01},(0,12,5))` |

- [x] **Step 2 · 确认红灯。** `p21_tests joint_summary`。预期使用了已交类别总数作为需求分母，或错误累加索引。
- [x] **Step 3 · 最小实现。** 在 `joint_summary.py` 按第 5.2 节分别归集。质量未交 None，已交按表头无效、空、需核实、覆盖或完整性、仅提示、未发现异常的首个命中取 1–6。无害信号重复可仅提示，日历重复影响该日使用，未引用班表空档仅保留覆盖事实。每类收集动作只列一次并附全部受影响明细，受影响总数取主键并集。保留已知与未知边界及 device、reference，不累计待定标记。
- [x] **Step 4 · 回归。** `p21_tests joint_summary joint_items joint_scope`，本项及所列依赖全绿，零失败、零错误。
- [x] **Step 5 · 本地提交。** `p21_commit "Reconcile five independent summaries and candidate quality levels" joint_summary.py tests/test_joint_summary.py`。

### Task 8: 整体标题与多异常保留

**Files:**
- Create: `apps/maintenance/joint_report.py`
- Test: `apps/maintenance/tests/test_joint_report.py`

**Interfaces:**
- Consumes: `Sources` 和 `Sections`，顺序调用任务 2、4、6（含 5）、7。以原始 current.problems、replacements 及实际进度参与优先级，不用专项标题覆盖。
- Produces: `joint_report.assemble(src: Sources, sections: Sections) -> JointReport`。`JointReport(gaps, scope, sections, items, summary, rank, title, notice)`。设备及历史来自 gaps，交叉从 items 逐项回溯。标题逐字对应第 6.1 节，notice 为全局固定限制语。

- [x] **Step 1 · 逐例写失败测试。** 每行除核心断言外都核对原专项、三层顺位和标题、未受影响事实、动作、索引及正式总数。`rank` 指整体，`item_rank` 指单项，质量按第 6.3 节。复用 J17、J21–22、J35、J43、J44，按第 6.4 节九行逐项断言 `assert pairs == [(1,6),(1,6),(4,9),(3,9),(4,9),(4,9),(3,9),(3,9),(1,6)]`，每对为单项及整体，后两项独立进度均 done。另对 J35 唯一未标相符断言 `assert (i.rank,i.cause,r.rank) == (1,7,6)`，原生信号仍为 12。

| 组 | 测试方法 | 输入及附加核对 | 核心断言 |
|---|---|---|---|
| J47 | `test_local_and_shared_damage` | 单侧、豁免、共用复核和整稿损坏分别核验。全排除仅豁免损坏，对照豁免有效 | `assert ranks == [4,4,1,1] and exempt_totals == (0,(None,0,0)) and intact.rank == 10` |
| J48 | `test_damaged_and_replaced` | 当前损坏且所选模板已被生效版替代。另测待审先退回及未生效三态不触发 | `assert r.rank == 1 and current.problems and current.replacements and not r.items and not live_matches` |
| P01 | `test_review_damage_signal_conflict` | 共用复核损坏，清单信号冲突仍可见 | `assert rank == 1 and not items and signal_quality == 3 and conflicts` |
| P02 | `test_reselection_and_header` | 重选和无效日历，保留原稿参考 | `assert rank == 2 and calendar_quality == 1 and reference and not items` |
| P03 | `test_no_draft_all_lists` | 无稿交四类 | `assert rank == 3 and provided == 4 and actions == ("create_draft",) and total is None` |
| P04 | `test_maintenance_damage_inspection_conflict` | 维护侧配置受损且可能隐藏需求，点检信号冲突 | `assert rank == 4 and total is None and inspection.cause == 1` |
| P05 | `test_pending_and_model_difference` | 待判断与已知型号差异同在，对照底层待选文件相符 | `assert rank == 5 and known_item.cause == 2 and pending_pair == (5,5)` |
| P06 | `test_conflict_plus_missing_roster` | 本任务冲突与另一项缺班表，去掉冲突后其他核对正常 | `assert (rank,control.rank) == (6,8) and missing_before == missing_after == (B,)` |
| P07 | `test_bad_document_and_wrong_reset` | 同项厂家坏表头及信号复位不同 | `assert (rank,item_rank,cause,document_quality) == (6,1,2,1) and document_progress == "blocked"` |
| P08 | `test_zone_difference_and_document_match` | 两有效表头异区且厂家相符，对照日历无来源 | `assert (rank,pair_count,doc.primary) == (6,1,"match") and control.rank == 9` |
| P09 | `test_no_required_list` | 厂家每班三类均未交，对照 J43 已交无关资料 | `assert (rank,missing,item_rank,unrelated.rank) == (7,3,2,7)` |
| P10 | `test_one_then_both_headers_invalid` | 文件相符、信号坏表头，对照两表头都无效 | `assert outcomes == [(9,3),(9,4)] and bad_headers == [1,2]` |
| P11 | `test_runtime_with_extra_bad_signals` | 纯运行量加无关异常信号 | `assert rank == 10 and signal_quality == 3 and (total,external) == (0,3)` |
| P12 | `test_move_duplicate_to_target` | 唯一日历需求、未引用日重复，移到目标日后必须处理 | `assert (rank,item_rank,calendar_quality) == (11,5,4) and control.rank == 6 and control.items[0].rank == 1` |

- [x] **Step 2 · 确认红灯。** `p21_tests joint_report`。预期损坏与重选、未交与受阻、仅有质量问题的顺位断言失败。
- [x] **Step 3 · 最小实现。** 在 `joint_report.py` 实现 `assemble`。依次判断无法核实（含损坏且重选）、重选、无稿、局部损坏、待判断、明细待澄清、所需全未交、部分未交、已交受阻、已知无需求、全部完成无差异。仅对可匹配范围生成 items，保留原稿参考、可信排除行及独立诊断。质量和正式限制始终显示。
- [x] **Step 4 · 回归。** `p21_tests joint_report joint_summary joint_items joint_cross joint_evidence`，本项及所列依赖全绿，零失败、零错误。
- [x] **Step 5 · 本地提交。** `p21_commit "Rank joint preflight outcomes without masking concurrent findings" joint_report.py tests/test_joint_report.py`。

### Task 9: 联合入口、历史和现有接口等价性

**Files:**
- Create: `apps/maintenance/asset_plan_candidates.py`
- Test: `apps/maintenance/tests/test_asset_plan_candidates.py`

**Interfaces:**
- Consumes: 任务 1、3、8 的 `prepare_candidates`、`read_sources`、`build_sections`、`assemble`，比较对象为正式入口和四个既有 `preflight_plan_*`，在同候选及同一业务证据下分别调用。
- Produces: `asset_plan_candidates.preflight_plan_candidates(asset_id: UUID, *, calendar: Candidate | None = None, roster: Roster | None = None, documents: DocumentList | None = None, signals: SignalList | None = None) -> JointReport`。下文 read 指此函数。

- [x] **Step 1 · 逐例写失败测试。** 用 `prepare_plan_review`、`submit_plan_review`、`decide_plan_review` 构造各轮状态，解锁后变更显式传有效 `expected_round`，借用 `test_activation_baseline` 和 `test_simulation_chain` 的诊断样本。复测任务 1、3 的顺序、调用次数和 J04 零业务 SQL。读 [冻结样本](../../../apps/maintenance/tests/signal_plan_fixtures.py) `legacy_signal_payload()`，原摘要 `f2b7162e3428a6163cfb4b58d7d44530dde3600e58308b09ae92cff489cb454f`。R04 按设计 01–16 输入顺序无、日、班、厂、信、日班、日厂、日信、班厂、班信、厂信、日班厂、日班信、日厂信、班厂信、全。固定期望 `expected = [(0,7,4),(3,4,3),(2,5,4),(1,6,4),(1,6,3),(5,2,2),(4,3,3),(4,3,2),(3,4,4),(3,4,3),(2,5,3),(6,1,1),(6,1,1),(5,2,2),(4,3,3),(7,0,0)]`，每组为已交需求、未交需求、缺资料明细。逐行检查已交类别及专项、是否走厂家路径、仅两日期资料均交且前提成立才对照。

| 组 | 测试方法 | 输入及附加核对 | 核心断言 |
|---|---|---|---|
| J01 | `test_invalid_and_unknown_asset` | 非法 UUID 和合法但无设备，含和不含厂家两路，无部分结果 | `assert codes == ["asset_not_found"]*4 and results == []` |
| J02 | `test_no_candidates` | 省略与全 None 相同，设备 A 及纯运行量分别核实 | `assert omitted == explicit and omitted.gaps == g and (omitted.rank,runtime.rank) == (7,10)` |
| J03 | `test_all_six_regions` | 全交核对六区域，原专项完整、交叉可回溯，四个准备和日历覆盖各一次 | `assert r.sections == expected_sections and r.gaps == g and r.summary.formal == (0,12,5) and calls == (1,1,1,1,1)` |
| J49 | `test_lifecycle_does_not_mutate` | 未送审、待审、退回、模拟核对完成、解锁后修改和禁止原样重送。各自核查锁、决定、理由及重送限制 | `assert before == after and r.gaps == g and current_checked` |
| J50 | `test_untrusted_history_isolated` | 损坏、来源无法重验、轮次归属异常、历史旧号及不同复位。当前按本稿核，不泄露另一设备 | `assert r.gaps.simulation == g.simulation and current_fields == live and not foreign_values` |
| J51 | `test_v1_and_candidate_changes` | 零 SQL 原样往返，换候选版重查，快照、摘要、决定及旧报告不变 | `assert pack(unpack(payload,digest)) == (payload,digest) and persisted == before and old == saved` |
| J52 | `test_native_reports_equal` | 仅班表、班表附日历、四类全交、零输入及单类，比较各自完整原对象含逐项阻断及计数 | `assert r.gaps == g and actual_sections == standalone_sections and unsubmitted == absent` |
| R04 | `test_all_sixteen_combinations` | 按固定表逐行核对，含组合 12 的三项受影响、两个排班提示 | `assert observed == expected and all(x == (0,12,5) for x in formal) and all(route_and_days)` |
| R07 | `test_legacy_interfaces` | 五个旧入口调用方式、结果类型、原生统计、错误及事务和格式 1。覆盖类型、设备、两次变化、数据库错误 | `assert contracts == originals and change_codes == ("activation_gaps_changed","documents_changed") and propagated is injected` |

- [x] **Step 2 · 确认红灯。** `p21_tests asset_plan_candidates`。预期公开入口缺失或联合与原入口的完整结果不同，确认合成记录和原版摘要先独立通过。
- [x] **Step 3 · 最小实现。** 在 `asset_plan_candidates.py` 按接口顺序只编排四步，不捕获并改写旧错误。当前和历史分别来自同次 gaps，保留 simulation、comparison、formal、scope。只读行为及两次变化在任务 10–12 用真实事务复核。
- [x] **Step 4 · 回归。** `p21_tests asset_plan_candidates asset_plan_calendar asset_plan_roster asset_plan_documents asset_plan_signals activation_service simulation_snapshot`，本项及所列依赖全绿，零失败、零错误。
- [x] **Step 5 · 本地提交。** `p21_commit "Expose an immutable joint candidate preflight for the latest asset draft" asset_plan_candidates.py tests/test_asset_plan_candidates.py`。

### Task 10: 业务只读与调用方事务所有权

**Files:**
- Test: `apps/maintenance/tests/test_joint_transactions.py`

**Interfaces:**
- Consumes: 任务 9 的 read，[ReadOnly](../../../apps/maintenance/tests/test_activation_service.py)、[settings()](../../../apps/maintenance/tests/test_document_transactions.py)、`connection.execute_wrapper` 和 `transaction_mode(mode)`。先完成下文私有库启动及冒烟。
- Produces: `tests/test_joint_transactions.py` 的 `JointTransactions(JointPlanFixture, TransactionTestCase)`，`observe(self, call: Callable[[], JointReport]) -> tuple[JointReport, tuple[str,...]]` 返回报告与业务 SQL，设置、锁、事务标识和副作用在调用边界断言。无新增产品接口。

- [x] **Step 1 · 写观测断言和回归用例。** 在两库按 standalone、outer、manual，零资料、单类、全交，以及两路各覆盖成功和受控失败。只统计被测调用。另对真正 DatabaseError 验证原异常向上传递，失败连接遵循数据库事务语义。

| 组 | 测试方法 | 输入及附加核对 | 核心断言 |
|---|---|---|---|
| R01 | `test_read_only_business_state` | 待审和解锁、正常和受阻，比较表计数、末记录、锁、决定和缺失的计数器 | `assert before == after and not writes and not row_locks and not initializations` |
| R02 | `test_caller_owns_transaction` | 含手动首次写前，后续读未提交新名，再分别由调用方提交或回滚，核对最终值 | `assert one_transaction and settings_after == settings_before and visible == own_name and persisted == expected` |
| R03 | `test_no_external_effects` | 在输入准备后和服务调用边界监视 MES、外部资料、网络、缓存、业务日志、任务、通知和工单。允许正常时区数据读取 | `assert external_calls == [] and not work_orders_created` |
| R05 | `test_queries_independent_of_candidate_size` | 每类 1 与 1000 行、单类与多类、相同业务证据和路径。重读分组在任务 12 用真实交错再测 | `assert small_queries == large_queries and small_tries == large_tries and not per_row_queries` |
| R06 | `test_no_lazy_or_mutable_results` | 递归遍历、deepcopy、尝试改字段、修改原列表及嵌套值后重查 | `assert queries == 0 and not mutable_or_orm and not tokens and old == saved and new != old` |
| X5 | `test_outer_transaction_survives_not_found` | 两路对未知 UUID 报错后读取外层未提交值，退出时分别决定提交或撤销 | `assert exc.code == "asset_not_found" and visible == own_name and after == before and usable` |

- [x] **Step 2 · 验证观测能力。** `p21_tests joint_transactions`。先使观测器面对一条已知合成 SELECT、一次测试内副作用探针及不等计数，确认能检出。若漏检先修观察，不能以空捕获证明只读。
- [x] **Step 3 · 验证真实调用。** 在 `tests/test_joint_transactions.py` 按表实现真实观察。SQLite 每次业务 SELECT 后看底层 `in_transaction`，监控中途事务切换。PostgreSQL 观察 transaction_timestamp、设置和 SQL，独立调用内部为 `(False,'repeatable read','on')`。禁止写 SQL 和业务行锁，外层设置前后一致。比较 SQL 时按路径与实际尝试次数分组。
- [x] **Step 4 · 回归。** `p21_tests joint_transactions && p21_pg_tests joint_transactions`，两库三种模式全通过，无未解释跳过。
- [x] **Step 5 · 本地提交。** `p21_commit "Verify joint preflight transaction ownership and absence of side effects" tests/test_joint_transactions.py`。

### Task 11: 单次真实交错提交

**Files:**
- Create: `apps/maintenance/tests/joint_race_fixtures.py`
- Test: `apps/maintenance/tests/test_joint_races.py`

**Interfaces:**
- Consumes: `JointPlanFixture`、任务 9 入口、[独立提交](../../../apps/maintenance/tests/test_document_races.py) 的 `independent_commits()` 和 `transaction_mode(mode)`、[interleave(read, write, needle)](../../../apps/maintenance/tests/test_simulation_read_races.py)、[信号观测样例](../../../apps/maintenance/tests/signal_race_fixtures.py)。
- Produces: `tests/joint_race_fixtures.py` 定义继承 `JointPlanFixture` 的 `JointRaceFixture`，提供 `JointRaceFixture.observe(self, *, inputs: dict[str, object], writes: tuple[Callable[[], None],...], schedule: str) -> Trace`。`Trace(before, during, fresh, attempts, points, ledgers, commits, error, queries)` 保存独立前后对照、期间报告或 None、读方各轮实际 facts/baseline、观察点、台账、已提交 PID、异常及 SQL。模式取 `self.mode`。

- [x] **Step 1 · 写观测断言和回归用例。** 写方沿用 `test_signal_races` 中的变更服务及版本前置条件，用实际读到的批号、复核号和末轮号。每个编号继承出 standalone、outer、manual 三组 TransactionTestCase。C01–12 和 C16 含厂及无厂各跑，C10–12 加零资料，C13–15 含厂，C15 加无厂编号对照。每种变体独立建稿并清理连接，按 C03、C07、C08、C11 分开提交各变体。每次比较整个报告 `assert during == (before if standalone else fresh)`，`assert len(attempts) == (1 if standalone else 2)`，写方已提交且 PID 不同，`before != fresh`，核对对应原始证据。表内变化均指 fresh 相对 before。

| 组 | 测试方法 | 输入及附加核对 | 核心断言 |
|---|---|---|---|
| C01 | `test_code_moves_signal_identity` | A 改 A-01，旧号唯一候选，所有共享身份一致 | `assert codes == {"A-01"} and signal_keys == {"a-01"} and not old_alias` |
| C02 | `test_name_changes_only` | 仅改名，结论可相同 | `assert names == {"新名称"} and before.rank == fresh.rank` |
| C03 | `test_change_draft_and_selection` | 仅建新稿增删项、另一次在单个事务内建稿复核并配置，核原集合及新数 | `assert number == prior+1 and ids == selected and new_kinds == (() if only_draft else (S,))` |
| C04 | `test_review_again` | 重作判断，排除一条、保持一条、另一条须重确认 | `assert review == prior+1 and not excluded_needs and kept and reconfirmed and not stale_matches` |
| C05 | `test_maintenance_pair` | 同批改高温报警、人工复位为高温预警、自动复位 | `assert batch == prior+1 and pair == ("高温预警","自动复位") and formal == control` |
| C06 | `test_inspection_only` | 仅改点检，检查原值、需求及结论 | `assert inspection == prior+1 and maintenance == old_maintenance and observed == new_parameters` |
| C07 | `test_switch_manufacturer_base` | 从底层状态分别改日历或每班，文件保持，base 取本次写入的底层规则 | `assert old == (W,S) and (new,external) == (((D,W),2) if base == "calendar" else ((D,B,W),4)) and S not in new` |
| C08 | `test_valid_exemption_change` | 维护全排除且可信点检，分别新增或更新豁免，设备动作同步 | `assert number == prior+1 and actions == expected_actions and inspection == original` |
| C09 | `test_current_template_replaced` | 现选模板新版生效 | `assert fresh.rank == 2 and current.replacements and not fresh.items` |
| C10 | `test_submission_only` | 仅送审，核原文不变、历史轮次、锁及快照 | `assert number == prior+1 and locked and snapshot == frozen and item_values == original` |
| C11 | `test_decide_or_return` | 待审时分别模拟核对完成、有理由退回，核末次状态、说明和编辑限制 | `assert (state,note,limits) == expected_decision and history == committed` |
| C12 | `test_only_historical_template_changes` | 仅已移除且历史引用模板生效换版 | `assert history != previous and not current.replacements and fresh.rank != 2` |
| C13 | `test_ledger_model_only` | 仅型号 X 改 Y，D/V3/12 完整只列 Y，比较两侧关系及所有问题 | `assert model == "Y" and doc.relation == "different" and ledger_side != old_side` |
| C14 | `test_ledger_manufacturer_only` | 仅制造商甲公司改乙公司 | `assert manufacturer == "乙公司" and doc.makers != old_makers` |
| C15 | `test_code_and_model_atomically` | 一次事务改编号和型号，两侧来自同一组；无厂只核编号 | `assert observed_pair == (("A-01","Y") if with_ledger else ("A-01",None)) and signal_keys == {"a-01"}` |
| C16 | `test_both_batches_atomically` | 同次合法改维护及点检，核两批原值、交叉、需求及正式统计 | `assert batches == (m+1,o+1) and summary == independent_summary and cross == expected_cross` |

- [x] **Step 2 · 验证观测能力。** `p21_pg_tests joint_races`。在 PostgreSQL 以 `schedule='once'` 验证非空记录、一次 on_commit、不同连接、确定性落点和超时均生效，断开交错时计数断言必须能失败。
- [x] **Step 3 · 验证真实调用。** 在上述两个测试文件实现观测。独立调用在读取资产的 SELECT 已执行后释放写方，保持完整旧快照，下次新调用见新值。outer/manual 用 READ COMMITTED，在读方第一次 `activation_consistency._read_once` 入口释放写方（已读前点及适用的首份台账）。以线程过滤的 wraps 记录实际读取，不能替换返回值。写方 `transaction.atomic()`，有界等待，finally 关闭连接。逐轮核对正式报告及共享 UUID、编号、名称，同步检查第 8.2 节全部坐标、计数、末记录及快照内容。SQLite 只作显式跳过。
- [x] **Step 4 · 回归。** `p21_pg_tests joint_races && p21_tests joint_races`，PostgreSQL 至少 48 个基本组合并完成各路径和变体，SQLite 仅跳过真实 PostgreSQL 交错。
- [x] **Step 5 · 本地提交。** `p21_commit "Exercise joint candidate preflight during committed changes in three transaction modes" tests/joint_race_fixtures.py tests/test_joint_races.py`。

### Task 12: 真实中间值、整份重读与候选隔离

**Files:**
- Modify: `apps/maintenance/tests/joint_race_fixtures.py`
- Test: `apps/maintenance/tests/test_joint_retries.py`

**Interfaces:**
- Consumes: 任务 11 的 `JointRaceFixture.observe` 和 Trace，使用 [台账中间值测试](../../../apps/maintenance/tests/test_document_races.py) 及 [信号证据测试](../../../apps/maintenance/tests/test_signal_evidence.py) 的观察方式。
- Produces: `tests/test_joint_retries.py` 定义 `JointRetries(JointRaceFixture, TransactionTestCase)`。扩充 `tests/joint_race_fixtures.py` 的 schedule 支持 `twice, asset_aba, ledger_aba, mutate, stable`。实际尝试以读方 `_read_once` 调用计，额外 `_read_facts` 补证单记。

- [x] **Step 1 · 写观测断言和回归用例。** outer/manual 各在 READ COMMITTED 验证两轮，适用时同时验证两路。除明确写出独立分支的断言，下表重读期望只用于 outer/manual。独立快照另核 F3–F8 及 F12，快照建立后写入时 `assert tries == 1 and during == before`，新调用核对最后已提交状态及当次候选。F9/F10 另用两库均发现的 TransactionTestCase，不受 PostgreSQL 跳过装饰影响。`tries` 表示尝试数，`expected_code` 无厂为 `activation_gaps_changed`，含厂为 `documents_changed`。报错还要核原刷新提示及空结果。

| 组 | 测试方法 | 输入及附加核对 | 核心断言 |
|---|---|---|---|
| F1 | `test_code_then_maintenance` | 两轮分别变编号和维护配置。另测含厂首次只改型号、次轮只改计划 | `assert tries == 2 and error.code == expected_code and during is None and commits == 2` |
| F2 | `test_inspection_then_draft` | 两轮分别改点检和建新稿 | `assert tries == 2 and error.code == expected_code and during is None and seen_batches == expected_batches` |
| F3 | `test_observed_code_aba` | A→B→A。首轮实际读到 B 必须重读，独立快照始终 A 可一次 | `assert (middle,tries) == (("A",1) if standalone else ("B",2)) and final_code == "A"` |
| F4 | `test_model_aba_and_timestamp` | 固定时间戳 X→Y→X，另做只改 updated_at。检查三次实际台账值 | `assert models[:3] == ["X","Y","X"] and len(set(stamps[:3])) == 1 and tries == timestamp_only_tries == 2` |
| F5 | `test_maker_aba_and_timestamp` | 固定时间戳甲→乙→甲，另做只改时间戳，核制造商关系 | `assert makers[:3] == ["甲公司","乙公司","甲公司"] and len(set(stamps[:3])) == 1 and tries == timestamp_only_tries == 2` |
| F6 | `test_tail_without_task_change` | 只送审或决定，含零资料，核末轮、历史来源、载荷及锁定 | `assert task_text == original and observed_tail == committed_tail and during == fresh` |
| F7 | `test_mutate_all_inputs_during_retry` | 准备后变更四个表头、列表、字段、位置和嵌套机型，另提交计划修改。与新计划加旧候选独立对照 | `assert tries == 2 and prepare_calls == (1,1,1,1) and during == frozen_control and fresh != during` |
| F8 | `test_optional_ledger_controls_retry` | 无厂家只改型号和制造商，另测合法空厂家、无效表头。仅后两者用台账 | `assert ledger_calls == (0,6,6) and attempts_by_case == (1,2,2)` |
| F9 | `test_persistent_partial_damage` | 维护稳定损坏，点检有效，区分补证与新尝试 | `assert tries == 1 and error is None and during.rank == 4 and inspection == control` |
| F10 | `test_old_reports_remain_detached` | 同证据两次、再改输入、计划及台账，新调用才取新值 | `assert one == two == saved and new != saved and old_queries == 0` |
| F11 | `test_one_retry_for_all_sections` | 两路首轮不稳次轮稳定，按 R05 再比小大输入。对照两轮变化 | `assert tries == 2 and during == fresh and small_sql == large_sql and failure_codes == ("activation_gaps_changed","documents_changed")` |
| F12 | `test_calendar_and_roster_frozen_together` | 首次读取后改原日历和班表，触发计划变化，核自然日、归属日与班次及分析次数 | `assert (calendar_prepares,roster_prepares,summaries) == (1,1,1) and same_coverage and during == frozen_control` |

- [x] **Step 2 · 验证观测能力。** `p21_pg_tests joint_retries`。核对真实提交 PID、各轮事件及读取结果。计划观察点、实际中值或重读没有命中预设时，先修测试时序，不放宽断言。
- [x] **Step 3 · 验证真实调用。** 在两测试文件实现各落点。twice 分别在两次前点之后、实际读取前写入。asset_aba 在第一次实际读前改号、读后恢复。ledger_aba 在首轮第 1 次台账读取后改、实际第 2 次取值后恢复，第 3 次确认。mutate 在候选固定后、首轮实际读后修改原输入并提交变更，使后点失配。stable 不写。无厂允许提前作废，含厂逐轮校验三次台账。F4、F5 仅修改对应列保持原时间戳，另只更新时间戳作对照。稳定重读只构建一套专项，失败不构建，禁止第三轮。独立调用仍以快照可见性为准，未观察到的中间变化不要求重试。
- [x] **Step 4 · 回归。** `p21_pg_tests joint_retries joint_races joint_transactions && p21_tests joint_retries joint_transactions`，受控重读和真实交错在 PostgreSQL 全绿，SQLite 跳过仅限确需 PostgreSQL 的用例，稳定及旧报告断言两库通过。
- [x] **Step 5 · 本地提交。** `p21_commit "Verify bounded retries and immutable inputs across observed changes" tests/joint_race_fixtures.py tests/test_joint_retries.py`。

## 任务 10–12 和最终验收使用的 PostgreSQL 16

执行者在本工作树根目录使用独立 zsh 会话。任务 10–12 可共用同一本轮实例，每次 Django test 创建及销毁测试库。最终验收重新启动新实例。每个代码块独立核对退出码 0。任何一步失败都停止后续验收并执行本次实例的停机核验。不得改指现有数据库，不将日志、数据库或真实资料纳入 Git。

**启动。** 用 mktemp 新建仅当前用户可访问的目录，启动前确认属主和权限。只监听私有 Unix 套接字，禁止 TCP。若启动异常先检查本次目录日志和进程状态。

```sh
PG_BIN=/opt/homebrew/opt/postgresql@16/bin
P21_DIR=$(mktemp -d /private/tmp/tpm-p21-db.XXXXXXXX) &&
[[ "$P21_DIR" == /private/tmp/tpm-p21-db.???????? ]] && test -O "$P21_DIR" && test -d "$P21_DIR" &&
test "$(stat -f %Lp "$P21_DIR")" = 700 &&
"$PG_BIN/initdb" -D "$P21_DIR/data" -U "$(id -un)" -A trust -E UTF8 --locale=C &&
"$PG_BIN/pg_ctl" -D "$P21_DIR/data" -l "$P21_DIR/server.log" -o "-h '' -k $P21_DIR -p 55621" -w start
```

**创建和冒烟。** 仅新实例创建一次空库。检查实际数据库名、用户、数据目录、本地连接和 PostgreSQL 16。`p21_pg check` 应报告 0 个问题。保护不通过不得启动迁移检查或测试。

```sh
export DB_HOST="$P21_DIR" DB_PORT=55621 DB_USER="$(id -un)" DB_NAME=tpm_p21 DB_PASSWORD="" ALLOWED_HOSTS=testserver,example.test
p21_pg() {
  local actual
  [[ "$P21_DIR" == /private/tmp/tpm-p21-db.???????? ]] && test -O "$P21_DIR" && test "$DB_HOST" = "$P21_DIR" && test "$DB_PORT" = 55621 &&
    test "$DB_USER" = "$(id -un)" && test "$DB_NAME" = tpm_p21 && test -S "$P21_DIR/.s.PGSQL.55621" || return 1
  actual=$("$PG_BIN/psql" -XAt -v ON_ERROR_STOP=1 -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -c "SELECT current_database(), current_user, current_setting('data_directory'), inet_server_addr() IS NULL, current_setting('server_version_num')::int / 10000") || return 1
  test "$actual" = "tpm_p21|$DB_USER|$P21_DIR/data|t|16" &&
    "$PY" manage.py "$@" --settings=config.settings
}
p21_pg_tests() {
  local part
  local -a labels
  labels=()
  for part in "$@"; do labels+=("apps.maintenance.tests.test_${part}"); done
  p21_pg test -v 2 "${labels[@]}"
}
[[ "$P21_DIR" == /private/tmp/tpm-p21-db.???????? ]] && test -O "$P21_DIR" && test -S "$P21_DIR/.s.PGSQL.55621" &&
"$PG_BIN/createdb" -h "$P21_DIR" -p 55621 -U "$DB_USER" tpm_p21 &&
p21_pg check
```

**专项回归。** 完成任务 12 后在两库跑全部新增模块。按完整测试名核对 J、P、C、F、R 和 X 的各变体，不能以某个方法通过来代替整组验收。

```sh
P21_MODULES=(joint_input joint_scope joint_sources joint_evidence joint_cross joint_items joint_summary joint_report asset_plan_candidates joint_transactions joint_races joint_retries)
p21_tests "${P21_MODULES[@]}" && p21_pg_tests "${P21_MODULES[@]}"
```

## R08 · 全分支审查与同提交双库验收

- [x] 对照 `git diff --stat f54f12a HEAD` 做整分支独立审查，逐条复核设计第 12 节五项细则及所有变体。修复后重跑受影响任务。审查通过、工作树干净，记录待验收 SHA。按停机段关闭专项实例，再在新私有实例执行启动及冒烟。
- [x] 执行下列一次性检查。两库使用同一 SHA 和合成数据，要求项目自检 PASS、差异干净、两次系统检查 0 问题、两次迁移检查 No changes detected、两套全量均 OK。检查前后 SHA 和工作树不变。任一非零退出须保留日志并报告，不能用最后一条成功覆盖先前失败。

```sh
test -z "$(git status --porcelain)" && git rev-parse HEAD &&
./scripts/codex-check && git diff --check f54f12a HEAD &&
"$PY" manage.py check --settings=config.test_settings &&
"$PY" manage.py makemigrations --check --dry-run --settings=config.test_settings &&
p21_tests > "$P21_DIR/sqlite.log" 2>&1 &&
p21_pg check && p21_pg makemigrations --check --dry-run &&
p21_pg_tests > "$P21_DIR/postgresql.log" 2>&1
```

- [x] 逐个核对三份 `-v 2` 日志。下行 `test_full_suite_manifest` 是验收时对日志执行的核对，独立于 Django 发现集。baseline 取任务 1 前保存的完整名称，sqlite、pg 为两库完整名称集合，skip 集合另存每条理由。race_names 为展开三种模式后 16 个 C 组在 PostgreSQL 的完整方法名集合，变体另行核对。按方法、类和模块还原全名，核对无重复、发现数等于实际执行数（含跳过），每库通过数加跳过数等于总数，未覆盖变体单列。与 [上一阶段实测记录](../../../STATUS.md#verification) 比较已有测试及 PostgreSQL 唯一 SQLite 专用跳过，逐个解释新增与任何变化。

| 组 | 验收检查 | 比较范围 | 核心断言 |
|---|---|---|---|
| R08 | `test_full_suite_manifest` | 旧 1,533 项全保留，两库发现集相同、零失败错误、无共同跳过，新增真实交错全部在 PostgreSQL 执行 | `assert len(baseline) == 1533 and baseline <= sqlite == pg and failures == errors == 0 and not sqlite_skip.intersection(pg_skip) and len(race_names) >= 48 and race_names <= pg - pg_skip` |

**停机。** 每轮成功或失败后仅对本轮私有实例执行，核实数据路径和 pid 文件再停。确认 pg_ctl 报停机且 PID 文件及套接字均消失。若从未启动则记录没有运行的实例，不转向其他目录。

```sh
[[ "$P21_DIR" == /private/tmp/tpm-p21-db.???????? ]] && test -O "$P21_DIR" &&
test -d "$P21_DIR/data" && test -f "$P21_DIR/data/postmaster.pid" &&
test "$(sed -n '2p' "$P21_DIR/data/postmaster.pid")" = "$P21_DIR/data" &&
"$PG_BIN/pg_ctl" -D "$P21_DIR/data" -m fast -w stop &&
test ! -f "$P21_DIR/data/postmaster.pid" && test ! -S "$P21_DIR/.s.PGSQL.55621"
```

- [x] 在获准实施后将审查结果、实际 SHA、命令、两库数量/耗时/退出码、跳过原因、未覆盖范围、停机记录及 100 组实测索引写回本计划、[STATUS.md](../../../STATUS.md) 和 [Task 12 待办](2026-11-30-equipment-maintenance-backlog.md)。只把已验证的步骤改为完成。执行 `./scripts/codex-check && git diff --check`，通过后用 `git add -- STATUS.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md docs/superpowers/plans/2026-12-22-joint-plan-candidate-preflight.md` 和 `git diff --cached --check && git commit -m "Record phase twenty-one joint preflight acceptance" -- STATUS.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md docs/superpowers/plans/2026-12-22-joint-plan-candidate-preflight.md` 本地提交上述三份文档，区分实际验收 SHA 与其后的记录提交。停在合并前验收审定。

**批准边界。** 这份计划将 J01–J52、P01–P12、C01–C16、F1–F12 和 R01–R08 映射为 100 个主验收组。X1–X5 为额外防回归检查，不改变业务组数。实施、独立审查和双库验收结果见下文。

## 场景实测索引

2026-12-22（纽约），本地分支 `codex/task12-phase-twenty-one`。从 `8035eaa` 开始，设计 `f54f12a`、计划 `bb9664d` 及审批记录 `03e2413`、`d7f0d59` 均在本分支。双库全量验收使用干净提交 `57611efbd5926ba706130ef290a22450740b03f4`。其后仅提交验收文档，等用户审定。未推送、未建 PR、未合并。

[联合只读入口](../../../apps/maintenance/asset_plan_candidates.py) 接受设备 UUID 和 0～4 类资料。调用方在复制完成前须保持输入稳定。是否提交厂家清单决定读取路径，有效空清单和坏表头均走含台账路径。四个专项共用同一份正式报告，班表复用日历覆盖。与计划提交相比，新增 9 个产品模块、12 个测试模块及 3 个测试辅助文件。既有入口、历史快照、表结构和依赖均未改动。

### 逐项审查和实测结果

12 项均按顺序完成实施和独立审查，任务 4 经修复后复审通过。表内各编号对应上文同号测试，链接指向实际测试文件。C、F 组乘数含独立命名的变体和不同事务模式，省略乘数表示 1 项。各模块测试数包含补充回归，`subTest` 不另计。R08 单列在表后。

| 任务 | 测试模块 | 已核对的场景 | SQLite 通过 | SQLite 跳过 | PostgreSQL 通过 | 本地提交 |
|---|---|---|---:|---:|---:|---|
| 1 | [四类输入只固定一次](../../../apps/maintenance/tests/test_joint_input.py) | J04、J07、J08、X1 | 4 | 0 | 4 | `25021f1` |
| 2 | [明细范围和实际需求](../../../apps/maintenance/tests/test_joint_scope.py) | J09、J10、J11、J12、J13、J14、J15、J16、J17 | 18 | 0 | 18 | `2c76cbf` |
| 3 | [一次读取和四份原生报告](../../../apps/maintenance/tests/test_joint_sources.py) | J05、J06、J19、J20、X2 | 6 | 0 | 6 | `04179e8` |
| 4 | [提供、进度、结论三列独立](../../../apps/maintenance/tests/test_joint_evidence.py) | J18、J29、J30、J31、J32、J33、J34、J35、J36、J44 | 19 | 0 | 19 | `9f2ef8e`、`6b13a1a` |
| 5 | [按可信证据分别核对交叉问题](../../../apps/maintenance/tests/test_joint_cross.py) | J21、J22、J23、J24、J25、J26、J27、J28、X3 | 14 | 0 | 14 | `f0fa3ff` |
| 6 | [一项一个主体及全部并存原因](../../../apps/maintenance/tests/test_joint_items.py) | J37、J38、J39、J40、X4 | 11 | 0 | 11 | `d21c160` |
| 7 | [专项质量、五层统计和影响索引](../../../apps/maintenance/tests/test_joint_summary.py) | J41、J42、J43、J45、J46 | 15 | 0 | 15 | `620a3f2` |
| 8 | [整体标题与多异常保留](../../../apps/maintenance/tests/test_joint_report.py) | J47、J48、P01、P02、P03、P04、P05、P06、P07、P08、P09、P10、P11、P12 | 20 | 0 | 20 | `c9bedf4` |
| 9 | [联合入口、历史和现有接口等价性](../../../apps/maintenance/tests/test_asset_plan_candidates.py) | J01、J02、J03、J49、J50、J51、J52、R04、R07 | 12 | 0 | 12 | `824ca7c` |
| 10 | [业务只读与调用方事务所有权](../../../apps/maintenance/tests/test_joint_transactions.py) | R01、R02、R03、R05、R06、X5 | 7 | 0 | 7 | `7406a0e` |
| 11 | [单次真实交错提交](../../../apps/maintenance/tests/test_joint_races.py) | C01×6、C02×6、C03×12、C04×6、C05×6、C06×6、C07×12、C08×12、C09×6、C10×9、C11×18、C12×9、C13×3、C14×3、C15×6、C16×6 | 0 | 126 | 126 | `e83969f` |
| 12 | [真实中间值、整份重读与候选隔离](../../../apps/maintenance/tests/test_joint_retries.py) | F1×6、F2×4、F3×3、F4×3、F5×3、F6×18、F7×3、F8×3、F9、F10、F11×2、F12×6 | 2 | 51 | 53 | `4e94651` |

**R08 发现集对账。** 从两库全量日志提取模块、类、方法组成的完整名称，逐条比对结果及跳过理由。两库无重复、无缺项、无共同跳过。与 `bb9664d` 的 SQLite 基线和上阶段实际合并 `5155d72` 的 PostgreSQL 全量逐项比较，原 1,533 项全部保留，原结果和跳过原因均相同。新增 167 个测试方法定义，继承展开后为 305 个不同的完整测试名，PostgreSQL 全部通过。J、P、C、F、R 分别为 52、12、16、12、8 组，合计 100 组。前 99 组和 X1–X5 均在相应模块找到实际执行记录。R08 使用全量日志独立核对，未把它计入 Django 测试。未发现漏跑的计划变体。

- C01–C16 覆盖独立快照、已有事务、手动事务。每种模式含厂家 20、无厂家 18、零资料 4，共 126 项，含 48 个基本组合。C03 建稿并配置、C07 切换到每班、C08 更正豁免、C11 退回另设方法。按写方独立连接、提交回调、读方实际证据及前后整份对照确认交错。断开写入的反例使 126 项全部失败。
- F1–F12 共 53 项，独立快照 13、已有事务 19、手动事务 19，另有两库均执行的 F9、F10。逐名复核 179 个 C、F 用例。两轮变化后按路径返回 `activation_gaps_changed` 或 `documents_changed`，不拼接跨轮结果。R05 在稳定和强制重读时均比较 1 行与 1,000 行，R07 的受控异常另由真实交错和调用方事务测试补证。
- R04 穷举 16 种提交组合。J46 的设备 A 已交 3 类，5 条可信明细中 4 条有需求。7 个需求已交 6 个，缺 1 个。五档明细数为 2／1／0／0／1。厂家问题 1 项、排班提示 2 项、未交需求 1 项，去重后影响 M02、M03、O01 三条。正式内部 0、外部 12、涉及 5 条，保持原值。
- 设计第 12 节五项细则分别落在 J18／J44 的缺字段判断，J25／J41 的同一日历证据去重，J22／P08 的引用和有效表头判定，J21／J24 的归属日越界与范围内缺行，J47 的全排除且豁免证据受损。J51 验证格式 1 快照、摘要、决定与旧报告，J52 核对四类原生报告，R07 核对五个既有入口。

### 审查修正

- 任务 4 在 `9f2ef8e` 后补充失败用例。`6b13a1a` 使班次多条命中、归属日冲突和干扰记录分别引用各自的位置和建议。相关 48 项回归通过。
- 整分支独立审查覆盖 `8035eaa..4e94651`。发现厂家同页机型去首尾空白后重复时，联合提示集合可能漏掉厂家类别。仅重复及另行缺少必填依据两个子例均先复现失败。`57611ef` 读取原生 `duplicate_member`，保留两处成员位置，按类别只计一次提示。两例分别为第 5、3 档，后者同时计质量问题和提示。
- 同次修正三条测试建议。任务 1 在调用前复制原输入，任务 5 在班次开始、班中、结束分别核实休息日及提示类型，任务 10 按所请求类别断言专项存在与行数。独立复审确认四项全部解决，无新增问题。

### 双库全量验收

执行上文的专项命令和 R08 命令块。实施前另跑 10 个既有模块，SQLite 79 项全部通过（18.771 秒）。`./scripts/codex-check` 返回 PASS，`git diff --check f54f12a HEAD` 无输出。两库 `manage.py check` 均为 0 个问题，`makemigrations --check --dry-run` 均为 `No changes detected`。下表各命令均退出 0，无失败或错误。

| 提交 | 校验范围与命令 | 发现 | 通过 | 跳过 | 用时（秒） |
|---|---|---:|---:|---:|---:|
| `bb9664d` | SQLite 基线 `p21_tests` | 1,533 | 1,246 | 287 | 100.108 |
| `4e94651` | SQLite 12 模块 `p21_tests "${P21_MODULES[@]}"` | 304 | 127 | 177 | 25.260 |
| `4e94651` | PostgreSQL 12 模块 `p21_pg_tests "${P21_MODULES[@]}"` | 304 | 304 | 0 | 141.367 |
| `57611ef` 对应代码 | SQLite `p21_tests joint_input joint_cross joint_summary joint_transactions` | 40 | 40 | 0 | 9.746 |
| `57611ef` | PostgreSQL `p21_pg_tests joint_input joint_cross joint_summary joint_transactions` | 40 | 40 | 0 | 19.556 |
| `57611ef` | 内存 SQLite 全量 `p21_tests` | 1,838 | 1,374 | 464 | 127.224 |
| `57611ef` | PostgreSQL 16.15 全量 `p21_pg_tests` | 1,838 | 1,837 | 1 | 417.045 |

SQLite 保留原 287 项 PostgreSQL 专用跳过，另跳过 126 项真实交错和 51 项并发重读。PostgreSQL 唯一跳过的是 `test_apply_rejects_sqlite_without_bypassing_vendor_guard`，已在 SQLite 通过。两个私有实例分别启动并通过冒烟检查，仅监听私有 Unix 套接字。每次测试释放测试库，专项实例停机后才新建全量实例。两次停机均确认 PID 文件和套接字消失。全量验收前后 SHA 相同，工作树干净。

**适用边界。** 本次只使用合成资料。已有事务按调用方可见性核对，未观察到的瞬时变化无法据此认定。现场仍须核实真实日历、排班、跨夜归属、厂家原件及台账、信号来源和触发复位规则。候选结果不消除正式待核，不授权批准、生效或派工。
