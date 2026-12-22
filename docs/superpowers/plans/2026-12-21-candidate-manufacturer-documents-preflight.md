# 第十九阶段 · 候选厂家技术资料只读预检 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 工程师为一台设备提交一版候选厂家资料清单，逐项核对台账、最新稿引用和逐页机型声明，定位全部待澄清证据，同时保留正式缺口。

**Architecture:** 按方案 B 新增独立只读服务。在内存中固定清单、分厂家归组和核对机型，通过既有一致性读取的可选扩展，同次取得完整缺口报告和专用台账证据。原服务不读新增字段，历史快照保持第 1 版。

**Tech Stack:** 仓库已有 Python 3.12、Django 5.2 LTS、冻结数据类、Django 测试框架、内存 SQLite、隔离 PostgreSQL 16。

**Spec:** Task 12 [已批准的第十九阶段设计，含 §9 验收表](../specs/2026-12-21-candidate-manufacturer-documents-preflight-design.md)。设计 `d93962c`，批准记录 `f3aa1f4`。**用户已批准计划 `af8dfac` 并选择 A。九项实施已完成，见[实施与验收记录](#实施与验收记录)。分支仅在本地，等待用户验收。**

## Global Constraints

- 仅在 `codex/task12-phase-nineteen` 现有独立工作树和合成数据上实施。保留原工作区、工作树及所有分支。未经另行授权不推送、开 PR、合并或发布。
- 唯一新增内部入口 `preflight_plan_documents(asset_id, *, candidate)`。一次一台设备、一版有序清单，可含多文件、多版本。一行只表达一页的一项声明。不选旧稿、历史轮次、厂家或明细。
- 文件名称、文件版本、页码必须同一行联合匹配。文本只去首尾空白，型号、厂家名称也逐字比较。厂家名称选填，不作第四个定位字段。不解析页段、推测版本新旧、机型系列、厂家关系或别名。
- 台账与计划、计划与资料、台账与资料独立展示。保留原文、原行、位置、全部原因及建议。不给权威来源，不代选、验真、绑定、修改、消项或推定缺失资料。未知不报零。
- 按最新稿可核实的 `document` 外部待核选择维护及点检项目。保留同次正式缺口、历史限制、送审锁和重送条件。仅供补资料，未批准、未生效、不可派工。
- 不改旧查询的参数、结果、错误语义，不扩充 `AssetRef`，不改第 1 版快照的编码、摘要、解码及核验。每次最多两次完整业务读取，持续不一致抛“读取期间设备台账或计划资料已发生变化，请刷新后重新预检。”不返回部分报告。
- 不写业务库、文件、业务日志或持久缓存，不加业务行写锁。无新表、迁移、依赖、页面、外部 API、授权、正式审批、资料库、PDF/OCR、链接或公式执行、MES、周期推导、排班或工单动作。

## Review Focus

1. **F1** 同厂同页多声明换序并同时重复、互补和冲突。每一型号的正反原行和组数稳定，不能覆盖早先证据（任务 2）。
2. **F2** 完整清单夹坏成员。可读型号仍可追查，不判整行有效、不当作重复、不据此排除其他型号（任务 2、3）。
3. **F3** 同页两厂都支持 X，或异厂只部分列 Y 且页码缺失。分别核实已证实歧义与潜在干扰，台账同名不能解歧（任务 3、5）。
4. **F4** 台账 X 冲突、计划 Y 确定不适用。交换两种型号，证据随型号移动，项目只计一次，两个问题都保留（任务 5、6）。
5. **F5** 型号或厂家首尾相同、中间变化且更新时间不动，或只改送审状态。观察实际使用值、整次读取次数和事务边界，不能靠最终文字判定（任务 7、8、9）。

---

## 验收索引

每项设计条件都有主测和可复核的结果。F1–F5 独立命名，不能仅用全量测试数代替。

| 编号 | 任务 | 必须留下的证据 |
| --- | --- | --- |
| D01 | 4、6、9 | 设备 A 第 2 稿 M03，D / V / 1，改台账前后两份报告及正式 (0, 11, 4) |
| D02 | 1、6、9 | 契约错误、坏表头、空集合三条独立路径 |
| D03 | 1、2 | 行、成员、可选字段全部问题和安全原值 |
| D04 | 1、3、5 | 型号精确比较，原始值与清理值分开 |
| D05 | 3 | 同行三字段、页码原样、各级未命中 |
| D06 | 2 | 三种声明各两种输入，六格真值表 |
| D07 | 2 | 重复、异源、交集和互补可追溯 |
| D08 | 2、5 | 未查询型号也查冲突，冲突按机型隔离，F1 |
| D09 | 3、5 | 制造商仅作辅助比对，缺省和异名分开 |
| D10 | 2、3、5 | 多厂、无名、混合来源按组保留，F3 |
| D11 | 2、3 | 定位、身份、声明、追溯四类损坏分开，F2、F3 |
| D12 | 5 | 两型号相同、不同、单缺与正反组合，F4 |
| D13 | 5、6 | §7.2 四行多异常，三层主结论和四层统计 |
| D14 | 4、6 | 两责任、三底层、重确认、排除、未知范围与已知数 |
| D15 | 4、6、9 | 设备错误、无稿、无相关项、各状态及整稿换版 |
| D16 | 4、6、7、9 | 局部与共用损坏、台账缺值、历史隔离、归属不可泄露 |
| D17 | 7、9 | 不增旧查询负担、不变旧快照、无写锁、报告可复制 |
| D18 | 7、8、9 | 双库三种事务场景、真实独立提交、有限重读及刷新错误，F5 |

## 文件与依赖

下表和各任务的相对文件均以 [apps/maintenance/](../../../apps/maintenance/) 为根。测试列位于其 `tests/`。除标注修改外均新建。旧模块只修改 [activation_consistency.py](../../../apps/maintenance/activation_consistency.py)。

| 任务 | 文件 | 测试 | 交付及依赖 |
| --- | --- | --- | --- |
| 1 | `document_input.py` | `document_fixtures.py`、`test_document_input.py` | 清单契约、原值和字段问题 |
| 2 | `document_pages.py` | `test_document_pages.py` | 依赖 1，页面、厂家组、声明和质量统计 |
| 3 | `document_lookup.py` | `test_document_lookup.py` | 依赖 2，联合定位、归属及单型号排扰 |
| 4 | `document_items.py` | `test_document_items.py` | 复用任务 2 的 PageKey，从已有 Current 选取项目与可信范围 |
| 5 | `document_source.py`、`document_compare.py` | `test_document_compare.py` | 依赖 3、4，台账值类型、三方事实和单项判定 |
| 6 | `document_report.py` | `test_document_report.py` | 依赖 5，组装七区报告与统计 |
| 7 | 修改 `document_source.py`、`activation_consistency.py` | `test_document_consistency.py` | 依赖 5，受保护的台账和计划联合读取 |
| 8 | 修改 `activation_consistency.py` | `test_document_transactions.py`、`test_document_races.py` | 依赖 7，事务路由和真实并发 |
| 9 | `asset_plan_documents.py` | `test_asset_plan_documents.py` | 依赖 6、8，公开内部入口与兼容性回归 |

## 执行约定

- 获批后才开始。根目录 `/Users/louiswang/.codex/worktrees/task12-phase-nineteen/TPM`。先读 [AGENTS.md](../../../AGENTS.md)、[CONTEXT.md](../../../CONTEXT.md)、[STATUS.md](../../../STATUS.md)、[Task 12 待办](2026-11-30-equipment-maintenance-backlog.md)、设计及本计划。记录计划提交为实施起点，核对分支、工作树和变更归属。
- 按任务顺序，每次只选一个行为，重复“写一个失败测试 → 运行确认红灯 → 最小实现 → 复跑绿灯 → 整理后复跑”。代码块是测试名和关键断言，局部值由步骤指定输入调用本项接口取得。未建模块时在测试内先用 `find_spec` 或 `hasattr` 断言新入口存在，再进行真实行为断言。收集、环境、拼写、夹具失败和跳过不算红灯。已有行为直接通过记作回归保护。
- 纯计算用 `SimpleTestCase`，合成稿用 `TestCase`，真实事务用 `TransactionTestCase`。测试值可用 `dataclasses.replace` 派生。所有输出使用冻结数据类、元组和不可变标量，位置从 1 开始。下文无类型的字段沿用其来源类型。错误含稳定代码、中文原因、追溯位置及补法。断言集合仅用于比较无序事实，原始展示仍按位置。
- 在工作树根的同一 zsh 终端定义以下函数。`p19_tests` 接受省略 `test_` 的模块或 `模块.类.方法`，无参数跑 SQLite 全量。每项红灯和绿灯用同一标签，记录结果和提交号，整理后跑所列回归。`p19_commit` 只提交列明文件，先核查差异再用。下列 11 个现有模块在 `f3aa1f4` 跑 90 项，通过 89、跳过 1 个 PostgreSQL 专属项，零失败。新增行为尚未验证。

```sh
export PY=/Users/louiswang/Maintenance/TPM/.venv/bin/python DEBUG=true PYTHONDONTWRITEBYTECODE=1
p19_tests() {
  local part
  local -a labels
  labels=()
  for part in "$@"; do labels+=("apps.maintenance.tests.test_${part}"); done
  "$PY" manage.py test --settings=config.test_settings -v 2 "${labels[@]}"
}
p19_commit() {
  local message="$1" file
  shift
  local -a files
  files=()
  for file in "$@"; do files+=("apps/maintenance/$file"); done
  git add -- "${files[@]}" && git diff --cached --check -- "${files[@]}" &&
    git commit -m "$message" -- "${files[@]}"
}
git status -sb
./scripts/codex-check && p19_tests trigger_rules inspection_rules activation_items activation_current activation_baseline activation_consistency activation_service simulation_snapshot roster_items roster_report asset_plan_roster
```

### Task 1: 固定候选输入和原始位置（D02–D04）

**Files:** 新建 `document_input.py`、`tests/document_fixtures.py`、`tests/test_document_input.py`。

**Interfaces:**
- Consumes: 本模块定义 `DocumentList(ref: str, version: str, source: str, rows: list[DocumentRow] | tuple[DocumentRow, ...])` 和 `DocumentRow(document: str, revision: str, page: str, kind: str, models: list[str] | tuple[str, ...], evidence: str, manufacturer: str | None = None, summary: str | None = None, source_ref: str | None = None, sheet: str | None = None, number: int | None = None)`。三类依据代码为 `complete / partial / exclude`。
- Produces: `prepare_documents(candidate: DocumentList) -> Prepared`，含 `header: Header`、`rows: tuple[Row, ...]`、`issues: tuple[Issue, ...]`。表头和行有同名清理字段、`raw`、`valid`（仅必填），行另有 `position, located, members_valid, issues`。`models` 保留每个成员位置，无效值为 `None`。`Issue(position: int | None, member: int | None, field: str, code: str, reason: str, advice: str)`，表头无行位置。`clean(value: object) -> str | None` 供后续比较复用。

- [x] **Step 1** 在夹具中写 `doc01() -> DocumentList`，精确使用设计 §1.1 的 `DOC-01 / 3 / 设备工程部合成样例`，甲公司 D / V / 1 完整列 X、Y，D / V2 / 1 部分列“示例”，原行 21、22，原文分别为“本页仅适用于 X 和 Y”“适用机型包括示例”。后文单页变体默认取第一行，需重复时复制原文和来源。
- [x] **Step 2** 按例逐条写测试。表头三项分别缺失，空集合、缺集合、迭代器或集合、夹杂字典行分别测。坏行同时给错误类型、空原文、布尔行号、空白厂家及 `[" X ", " ", "X"]`。另测整串机型、空列表、非文本、NUL、负行号、空摘要和嵌套不可复制对象。

```python
def test_envelope_and_empty_rows(self):
    with self.assertRaises(TypeError):
        prepare_documents(replace(doc01(), rows=iter(())))
    assert empty.header.valid and not empty.rows
    assert all(not p.header.valid and len(p.rows) == 2 for p in invalid_headers)
def test_positions_and_all_bad_fields(self):
    assert [(r.position, r.number) for r in mixed.rows] == [(1, 21), (2, None), (3, 21)]
    assert (bad.located, bad.valid, bad.members_valid) == (True, False, False)
    assert {"kind","evidence","manufacturer","models","number"} <= {i.field for i in bad.issues}
    assert bad.models == ("X", None, "X") and bad.raw.models == (" X ", " ", "X")
    assert {1, 2, 3} <= {i.member for i in bad.issues if i.field == "models"}
def test_freeze_before_input_mutation(self):
    assert (row.raw.page, row.page, row.models) == (" 012 ", "012", ("X-01", "X/Y, Z"))
    assert row.evidence == "=原文" and row.number == 10**5000
    assert all(i.reason and i.advice for i in data.issues)
```

- [x] **Step 3** 跑 `p19_tests document_input`。预期首例因无候选输入接口失败，随后分别观察错误行中断、误收布尔值、坏成员丢位或输入变化污染结果。
- [x] **Step 4** 在 `document_input.py` 实现上述类型和函数。外层只接受一版清单及 list/tuple，异常行隔离。先固定原值，原始可复制列表转元组，非安全对象只留类型与位置，避免调用自定义转换或执行内容。仅文本去首尾空白，拒绝空白、NUL 和错误类型。选填 `None` 代表缺省，行号只接受严格正整数。重复型号保留全部位置，成员仍有效。清单版本不填入行。
- [x] **Step 5** 原标签复跑，整理后跑 `p19_tests document_input roster_input`，全部通过，纯计算零 SQL。改变调用方的行和机型列表后旧值保持不变。
- [x] **Step 6** 提交 `p19_commit "Freeze candidate document inputs with traceable field errors" document_input.py tests/document_fixtures.py tests/test_document_input.py`。

### Task 2: 分页分厂家分析全部声明（D03、D06–D08、D10、D11、F1、F2）

**Files:** 新建 `document_pages.py`、`tests/test_document_pages.py`。

**Interfaces:**
- Consumes: `prepare_documents(candidate: DocumentList) -> Prepared`、`Row`。
- Produces: 本模块定义 `PageKey = tuple[str, str, str]`，依次为文件、版本、页码。`analyze_pages(data: Prepared) -> Catalog`，含 `data, pages: tuple[Page, ...], quality: Quality, counts: PageCounts, notices: tuple[Issue, ...]`。`notices` 记录各相关位置和原因。`Page(key: PageKey, groups: tuple[Group, ...], ambiguous: bool)`，`Group(manufacturer, positions, duplicates, alternatives, overlaps, conflicts)`。组内重复及异源组均为输入位置元组的元组，冲突按型号列明。`claims(data: Prepared, group: Group, model: str) -> Claims`，含 `yes, no, silent` 三类可信位置元组及 `state`。`Quality(total, located, unlocated, valid, invalid, auxiliary, affected)` 与 `PageCounts(files, versions, pages, duplicates, conflict_pages, ambiguous_pages)` 均为整数统计。

- [x] **Step 1** 写六格真值表、完整 X/Y 对 X/Z、部分 X/Y 加部分 Y/Z 和排除 W。再测同文换序、同原行、同范围异文或异源、坏来源、无名与混合来源。按设计 F1 固定各行号，穷举四行及增加两行后的排列。按输入位置取回原行号再比较。F2 两行原文同源，仅一行多一个空白成员。

```python
def test_three_kinds_inside_outside(self):
    assert states == [("yes","no"), ("yes","unknown"), ("no","unknown")]
    assert complete_pair == {"X":"yes","Y":"conflict","Z":"conflict","W":"no"}
    assert partial_pair == {"Y":"yes","W":"no","Q":"unknown"}
def test_sources_are_not_votes(self):
    assert repeated.duplicates == ((1, 2),) and different.alternatives == ((1, 2),)
    assert not broken_source.duplicates and not broken_source.alternatives
    assert [len(p.groups) for p in (single, mixed, unnamed_pair, two_makers)] == [1, 2, 2, 2]
    assert [p.ambiguous for p in (single, mixed, unnamed_pair, two_makers)] == [False, True, True, True]
def test_f1_all_orders_keep_each_claim(self):
    assert (z_yes, z_no) == ({23}, {21, 22, 24})
    assert (x.state, y.state, z.state) == ("yes", "yes", "conflict")
    assert (counts.duplicates, counts.conflict_pages) == (1, 1)
    assert (w_yes, w_no) == ({25, 26}, {21, 22})
    assert len(normalized_results_per_size) == 1
def test_f2_bad_member_is_not_a_set(self):
    assert (before.quality.invalid, before.counts.duplicates, after.counts.duplicates) == (1, 0, 1)
    assert not group_before.alternatives and bad.raw.models == ("X", " ", "Z")
```

- [x] **Step 2** 跑 `p19_tests document_pages`，确认缺少分析接口、只比相邻行、坏成员误判重复或组间投票会红。F1 行 21–26 依次为完整 X/Y、副本、部分 Z、排除 Z、部分 X/W、部分 Y/W。W 断言仅用于六行，归一化结果按四行和六行分别比较。
- [x] **Step 3** 在 `document_pages.py` 实现接口。每个定位字段齐全的行参与身份分组，即使声明受损。按有名厂家归组，无名各一组。按 §4.2 逐行给正、负或未表态，正负并存优先冲突。遍历组内所有有效声明提到的型号找冲突，另支持查询未提及型号。重复键为类型、成员集合、原文、来源引用、表名，忽略成员顺序、摘要、行号。来源字段损坏不归重复或异源。保留同向交集及原文位置。建立仅在本次预检使用的文件、版本、页面及厂家组索引，避免为每项重新分析整版清单。
- [x] **Step 4** 按 §7.3 实现前两层计数。逐级按齐全的前缀键去重，问题行取位置并集，辅助异常独立统计。重复按组，歧义和冲突各按页面去重。坏表头仍算自身质量。补断言 `assert q.total == q.located + q.unlocated == q.valid + q.invalid`，同页两厂各自冲突时 `assert (n.conflict_pages, n.ambiguous_pages) == (1, 1)`。
- [x] **Step 5** 原标签复跑，再跑 `p19_tests document_input document_pages`。24 和 720 种排列均全绿，统计、逐机型声明和原行归属不随顺序变。
- [x] **Step 6** 提交 `p19_commit "Group page evidence and evaluate every declared model" document_pages.py tests/test_document_pages.py`。

### Task 3: 精确定位并区分归属干扰和型号干扰（D04、D05、D09–D11、F2、F3）

**Files:** 新建 `document_lookup.py`、`tests/test_document_lookup.py`。

**Interfaces:**
- Consumes: `clean(value: object) -> str | None`、`analyze_pages(data: Prepared) -> Catalog`、`claims(data: Prepared, group: Group, model: str) -> Claims`。
- Produces: `locate(catalog: Catalog, key: PageKey) -> Location`，含 `key, page: Page | None, missing: str | None, related, possible, identity_risk`。后三者分别为同名其他版本或页的位置、潜在行位置、潜在归属干扰位置元组。`assess_model(catalog: Catalog, location: Location, model: str) -> Side`，含 `model, groups: tuple[Claims, ...], affected: tuple[int, ...], state: str`，按页面组序对应。定位须完整引用。仅在型号也已知时调用 `assess_model`。

- [x] **Step 1** 计划 D / V2 / 12，分别给 E / V2 / 12、再加 D / V1 / 12、再加 D / V2 / 18，最后加入精确行。逐一替换大小写、内部空格、全角、前导零、扩展名，区分 `012 / 12 / 第12页 / 10-15 / 3-12 / IV / A-5`。型号 `X-01` 对 `x-01 / X01 / X-1 / X -01 / Ｘ-01 / X系列`，用部分列举检查未知。
- [x] **Step 2** 逐例写 §5 的 21–25 行及 F2、F3。仅 21 完整 X、Y，有同厂 22 同页排除 X 但缺原文，或 25 排除 X 缺页码。23 写 18，24 写 E。再让 21–25 同时出现，按原行号核实受影响集合。另测定位全坏、只有部分字段可读、单纯追溯异常、同厂仅部分列 Y、双厂均支持 X。

```python
def test_joint_key_and_literal_model(self):
    assert misses == ["document", "revision", "page", None]
    assert exact.page.groups[0].positions == (4,) and set(exact.related) == {2, 3}
    assert trimmed.state == "yes" and all(s.state == "unknown" for s in variants)
def test_only_possible_rows_can_interfere(self):
    assert side.groups[0].yes == (1,) and side.state == "affected"
    assert affected_numbers == {22, 25} and not unrelated.affected
    assert fixed.state == "conflict" and trace_only.state == "yes"
    assert not nowhere.possible and possible_only.page is None and possible_only.possible
def test_f2_complete_list_cannot_disprove_y_until_repaired(self):
    assert (before.state, after.state) == ("affected", "no")
    assert before.groups[0].no == (1,) and before.affected == (2,)
def test_f3_identity_is_independent_of_model_claims(self):
    assert (uncertain.identity_risk, same_maker.identity_risk) == ((2,), ())
    assert (missing_page.state, same_page.state, other_page.state) == ("affected","ambiguous","yes")
    assert ambiguity_counts == [0, 1, 0]
    assert [c.state for c in both_support.groups] == ["yes", "yes"]
```

- [x] **Step 3** 跑 `p19_tests document_lookup`，预期缺少逐型号排扰失败。重点确认仅按型号排除乙厂部分 Y 会漏掉归属干扰。
- [x] **Step 4** 在 `document_lookup.py` 实现两函数。先按清理后的完整键查页，同名其他版页仅列相关位置。定位受损时至少一个有效字段且所有已知字段相符才列潜在行。全坏只留清单诊断。不能证明同属一个有名厂家则独立保留归属风险。无精确页但有潜在行按干扰处理。
- [x] **Step 5** 对已命中行和潜在行分别检查受损声明，仅可信的部分列举或排除且成员完整、未列查询型号时，可排除对该型号的影响。完整清单、坏类型或坏列表不可直接排除。保留全部组内证据，综合状态依次取 `ambiguous / conflict / affected / yes 或 no / unknown`。没有精确页且无潜在行返回 `absent`。不把歧义或受干扰的负面原行计为确定不适用。
- [x] **Step 6** 复跑 `p19_tests document_lookup document_pages`，F2、F3 各自通过。补齐同厂缺证转为冲突，异厂补齐页码转为歧义或排除，纯计算零查询。
- [x] **Step 7** 提交 `p19_commit "Separate document identity risk from model interference" document_lookup.py tests/test_document_lookup.py`。

### Task 4: 识别最新稿的厂家项目与未知范围（D01、D14–D16）

**Files:** 新建 `document_items.py`、`tests/test_document_items.py`。

**Interfaces:**
- Consumes: `PageKey`、[Current](../../../apps/maintenance/activation_current.py) 的 `rows, gaps, problems, replacements, reference, state` 和 [Gap](../../../apps/maintenance/activation_items.py) 的 `kind, code, item_id, position, values, field`。只读 `read_plan_activation_gaps(asset_id: UUID) -> GapReport` 的 `current` 作测试输入。
- Produces: `select_documents(current: Current) -> Selection`。`Selection(items: tuple[DocumentItem, ...], scope: str, pending: bool, total: int | None)`。`DocumentItem(gap: Gap, dependencies: tuple[Gap, ...], model: str | None, key: PageKey | None, missing: tuple[str, ...], reconfirm: bool)`，保留原始引用和全部关联缺口，`missing` 存缺字段名。

- [x] **Step 1** 用 [MixedRosterFixture.mixed()](../../../apps/maintenance/tests/roster_fixtures.py) 核实 M03。再用 `inspect_save(TriggerChange(self.other_o, "save", dict(maker.gap.values)), number=1)` 令点检与维护共用一页。用 [现有行变体](../../../apps/maintenance/tests/test_roster_items.py) 的 `assess / assess_inspection` 和 `item_gaps` 测三种底层、底层未选、参数缺失、清空、排除、非厂家、待判断、重确认，不手造错误的正式计数。
- [x] **Step 2** 无稿用 `make_asset("B")`，无相关项用 `SimulationFixture.ready()`。按 [CurrentTests](../../../apps/maintenance/tests/test_activation_current.py) 分别构造单侧损坏、共用复核损坏、豁免异常、最新稿明细丢失、模板待审或替换。

```python
def test_one_dependency_per_current_item(self):
    assert (maker.gap.position, maker.gap.task_id, maker.key, maker.model) == (5,"M03",("D","V","1"),"X")
    assert [g.code for g in maker.dependencies] == ["document","calendar","schedule","overnight"]
    assert [i.gap.position for i in shared.items] == [4, 5] and shared.total == 2
def test_underlying_and_external_checks(self):
    assert external == [("document","calendar"),("document","calendar","schedule","overnight"),("document","signal"),("document",)]
    assert (missing_underlying.total, unselected_rule.total, pending.total) == (1, None, None)
    assert missing_underlying.pending and unselected_rule.pending and reconfirm.reconfirm
def test_scope_never_revives_an_old_draft(self):
    assert (no_draft.total, none.total, damaged.total, stale.total) == (None, 0, None, None)
    assert stale.scope == "reselect" and stale.items == damaged.items == ()
    assert partial.scope == "partial" and partial.total is None
    assert [i.gap.task_id for i in partial.items] == ["M03"]
```

- [x] **Step 3** 跑 `p19_tests document_items`，预期选取接口缺失或把未选择实际规则误算为零。毫无相关项与无法核实必须可区分。
- [x] **Step 4** 在 `document_items.py` 按 `(item_id, position)` 关联同一明细的所有缺口，选 `kind == "external" and code == "document"`，按稿内位置排序。三定位字段缺一则 `key=None`。仅缺型号可查页。重确认保留参数供说明。缺 `underlying` 计已知项目且置 pending，缺 `rule` 或存在 `judgment` 待判断时，全稿总数未知。
- [x] **Step 5** 标记 `scope` 为 `unknown / reselect / no_draft / partial / known`。来源或共用复核无法建立范围时整体未知。任何生效替代停止整稿匹配，保留原参考。损坏可能隐藏项目才置总数未知，单侧仍保留可信项，豁免问题沿用原影响范围。只损坏历史不改变本次选择。
- [x] **Step 6** 跑 `p19_tests document_items activation_current activation_items trigger_rules inspection_rules roster_items`，全部通过。选择函数在 `assertNumQueries(0)` 内完成。
- [x] **Step 7** 提交 `p19_commit "Select verified manufacturer dependencies and retain unknown scope" document_items.py tests/test_document_items.py`。

### Task 5: 独立保留三方事实并选取单项主结论（D04、D08–D13、F3、F4）

**Files:** 新建 `document_source.py`、`document_compare.py`、`tests/test_document_compare.py`。

**Interfaces:**
- Consumes: `DocumentItem`、`Catalog`、`locate(catalog: Catalog, key: PageKey) -> Location`、`assess_model(catalog: Catalog, location: Location, model: str) -> Side`。
- Produces: `document_source.py` 的 `Ledger(id: UUID, asset_code: str, name: str, model: str, manufacturer: str, updated_at: datetime)` 保存原值。本任务不读数据库。`document_compare.py` 的 `compare_item(item: DocumentItem, ledger: Ledger, catalog: Catalog) -> Line`。`Line(item, location: Location | None, relation: str, ledger_side: Side | None, plan_side: Side | None, makers: tuple[str, ...], primary: str, findings: tuple[Finding, ...])`。`Finding(code: str, sides: tuple[str, ...], positions: tuple[int, ...], reason: str, advice: str)`，按问题合并来源和受影响侧。

- [x] **Step 1** 用任务 4 的 M03 依次替换型号和引用，未特别说明的两侧厂家均为甲公司。台账 X、计划 Y 时给完整 X、完整 Y、完整 X/Y、完整 Z，再给两条 F4 声明并交换型号。补“只缺型号”“只缺页”“两方均缺”“两方只差首尾空白”“表头无效”“重确认”。另让台账 X 被明确排除且计划型号缺失。以同机型 X 测同厂家、简称、未登记、非法厂家、异厂和 F3 双厂。
- [x] **Step 2** 写 §7.2 四行组合。完整 X、明确排除 X、重复完整 X、部分 Y 缺原文，原行 21–24。另给无关机型冲突、同页其他厂家冲突和多条无名，分别检查组内证据与单项主结论。

```python
def test_model_pairs_and_missing_fields(self):
    assert pairs == [("yes","no"),("no","yes"),("yes","yes"),("no","no")]
    assert both.primary == "different" and space_only.primary == "match"
    assert (no_plan_model.primary, no_plan_model.ledger_side.state, no_plan_model.plan_side) == ("incomplete","yes",None)
    assert (no_ledger_model.primary, no_ledger_model.plan_side.state) == ("insufficient","yes")
    assert no_page.location is None and no_page.relation == "different"
    assert not no_page.ledger_side and blocked.primary == "blocked" and blocked.location is None
def test_f3_no_automatic_manufacturer_selection(self):
    assert two.makers == ("same","different") and two.primary == "ambiguous"
    assert (alias.primary, absent.primary, other_model_conflict.primary) == ("maker","match","match")
    assert len(two.ledger_side.groups) == 2 and all(c.state == "yes" for c in two.ledger_side.groups)
def test_f4_conflict_follows_the_model(self):
    assert (xy.ledger_side.state, xy.plan_side.state) == ("conflict","no")
    assert (yx.ledger_side.state, yx.plan_side.state) == ("no","conflict")
    assert xy.primary == yx.primary == "conflict"
    assert {"conflict","inapplicable","different"} <= {f.code for f in xy.findings}
def test_explicit_exclusion_beats_missing_model(self):
    assert no_plan_model.primary == "inapplicable" and no_plan_model.plan_side is None
    assert {"incomplete","inapplicable"} <= {f.code for f in no_plan_model.findings}
def test_all_findings_survive_primary_choice(self):
    assert (line.primary, line.plan_side.state) == ("conflict","affected")
    assert {"conflict","affected","different","duplicate"} <= set(codes)
    assert "inapplicable" not in codes and len(codes) == len(set(codes))
    assert all(f.reason and f.advice for f in line.findings)
```

- [x] **Step 3** 跑 `p19_tests document_compare`，预期三方接口缺失或漏掉独立负面声明。只修当前红灯对应行为。
- [x] **Step 4** 定义 `Ledger`，在 `document_compare.py` 独立算型号关系 `same / different / unknown`，逐组用 `same / different / missing` 记录厂家比对，保留双方原值。厂家组有多个时保留各自状态，任一组同名也不能替代身份判断。台账空白只暂停依赖它的核对。缺页仍比较型号。有效引用只定位一次，两种型号各自取声明，相同型号也保留两个用途。表头无效或待重确认不使用旧值试核。
- [x] **Step 5** 实现 §7.1 单项第 1–11 顺位的代码 `blocked, ambiguous, conflict, affected, inapplicable, different, incomplete, absent, insufficient, maker, match`。逐一用同顺序构造最小情形，断言 `assert tuple(x.primary for x in examples) == expected_order`，预期值直接写上述常量。仅确定负面才计不适用。引用缺失含计划型号。无精确页又无潜在行才记未找到。无名、辅助错误、无害重复、异源一致、其他型号冲突只提示。每条保留独立问题、原行和核实建议，按优先级和输入位置排列。
- [x] **Step 6** 复跑 `p19_tests document_compare document_lookup document_items`，全部通过。检查冲突和干扰并存时两侧结论、原始负面证据与统计分类互不覆盖。
- [x] **Step 7** 提交 `p19_commit "Compare both models and retain independent document findings" document_source.py document_compare.py tests/test_document_compare.py`。

### Task 6: 汇总七区报告、三层结论和四层统计（D01、D02、D12–D16、F4）

**Files:** 新建 `document_report.py`、`tests/test_document_report.py`。

**Interfaces:**
- Consumes: `select_documents(current: Current) -> Selection`、`compare_item(item: DocumentItem, ledger: Ledger, catalog: Catalog) -> Line`、[GapReport](../../../apps/maintenance/activation_comparison.py)。先用合成台账值及同一稳定夹具的缺口报告验证纯计算。
- Produces: `build_document_report(catalog: Catalog, gaps: GapReport, ledger: Ledger) -> DocumentReport`。报告含 `ledger, catalog, gaps, selection, lines: tuple[Line, ...], quality_state: str, overall: str, stats: ItemStats, index: tuple[tuple[int, Finding], ...], notice: str`。索引中整数为计划位置。`ItemStats(total: int | None, matched: int, clarify: int, blocked: int, counts: tuple[tuple[str, int], ...])`。前两层统计用 `catalog.quality / catalog.counts`，第四层用 `gaps.current.counts`，不重算。

- [x] **Step 1** 用 `mixed()` 和 `doc01()` 重现 §1.1。只替换台账型号，随后只改清单表头、传空清单或增加未引用的异常页。写 §7.2 和 F4 的计数测试。同一问题跨两个项目按两个明细计，单个项目两侧同一问题只计一次。
- [x] **Step 2** 对照设计 §7.1 依次构造全部整体顺位。重点组合共用损坏与换版、换版与坏表头、表头无效且无稿、台账型号空白、单侧损坏、仅缺底层与未选实际规则。单侧损坏用 `mixed()` 第 2 稿让 `InspectionCounter._writer.update(number=4)`，只保留可信维护侧。用原有 `SimulationFixture` 的 `seed_round` 和 [BaselineTests](../../../apps/maintenance/tests/test_activation_baseline.py) 分开验证仅旧轮损坏、末轮快照损坏、历史来源未核、断链、他机决定，保留可信当前项。

```python
def test_m03_counts_before_and_after(self):
    assert first.lines[0].primary == "inapplicable" and second.lines[0].primary == "match"
    assert first.gaps.current.counts == second.gaps.current.counts == (0, 11, 4)
    assert (first.catalog.quality.total, first.catalog.counts.files, first.catalog.counts.versions, first.catalog.counts.pages) == (2,1,2,2)
    assert (first.stats.clarify, second.stats.matched) == (1,1)
    assert len(first.lines[0].item.dependencies) == len(first.gaps.formal) == 4
def test_one_item_many_findings(self):
    assert (q.total, q.located, q.valid, q.invalid, q.affected) == (4,4,3,1,4)
    assert (n.pages, n.duplicates, n.conflict_pages) == (1,1,1)
    assert (stats.total, stats.matched, stats.clarify, stats.blocked) == (1,0,1,0)
    assert [dict(s.counts).get("inapplicable", 0) for s in (first.stats, stats, f4.stats)] == [1,0,1]
    assert dict(two_items.stats.counts)["different"] == 2
def test_priorities_do_not_set_unknown_to_zero(self):
    assert [r.overall for r in ranked] == ["unknown","reselect","no_draft","invalid_header","partial","pending","clarify","none","match"]
    assert (bad.stats.blocked, empty.stats.clarify, unrelated.stats.matched) == (1,1,1)
    assert bottom.overall == other.overall == "pending"
    assert (bottom.stats.total, bottom.stats.matched, other.stats.total) == (1,1,None)
def test_restricted_ledger_and_unknown_counts(self):
    assert blank_model.overall == "partial" and blank_model.stats.total == 1
    assert blank_model.lines[0].plan_side.state == "yes"
    assert shared_damage.overall == "unknown" and shared_damage.stats.total is None
    assert partial.gaps.current.counts == (0, 8, 3) and partial.stats.total is None
def test_history_cannot_supply_or_erase_current_claims(self):
    assert corrupt.gaps.simulation.snapshot is None and corrupt.lines == intact.lines
    assert limited.gaps.comparison.extent == "部分可比" and limited.gaps.simulation.snapshot is not None
    assert "他机专属" not in repr(foreign) and "停写" in foreign.gaps.simulation.notice
    assert stale.lines == () and stale.gaps.current.reference and stale.stats.total is None
```

- [x] **Step 3** 跑 `p19_tests document_report`，确认缺少组装接口、误用问题条数或把坏历史当当前损坏会失败。先核实夹具形成了指定状态。
- [x] **Step 4** 在 `document_report.py` 按 §7 七区整合证据。完整保留 `gaps.current / simulation / comparison / formal / scope`。独立计算清单提示 `invalid_header / empty / review / notice / clean`，逐例断言 `assert [r.quality_state for r in samples] == ["invalid_header","empty","review","notice","clean"]`。整体按上表取首个成立项，相关台账型号缺失记部分核对。无关页错误不改变有效项。
- [x] **Step 5** 依 §7.3 统计。主结论唯一分箱，已知小计始终等于行数。完整范围才让总数等于小计。表头无效时保留全部已知项为未试核。按问题与明细去重，综合索引按优先级、计划位置、输入位置排列。报告包含中文结论、原行或输入位置、补正建议及“计划未绑定清单版本”“仅供补资料，未批准、未生效、不可派工”。超长整数不能格式化时保留原数并提示用位置追溯。
- [x] **Step 6** 跑 `p19_tests document_report document_compare activation_baseline activation_current roster_report`，全部通过。组装过程零查询，当前损坏与历史受限可分别解释。
- [x] **Step 7** 提交 `p19_commit "Summarize document preflight without altering formal gaps" document_report.py tests/test_document_report.py`。

### Task 7: 为现有证据校验增加可选台账读取（D16–D18、F5）

**Files:** 修改 `document_source.py`、`activation_consistency.py`，新建 `tests/test_document_consistency.py`。

**Interfaces:**
- Consumes: `Ledger`、[Asset](../../../apps/assets/models.py)、既有 `_point(asset_id: UUID) -> _Point`、`_read_once(asset_id: UUID) -> tuple[DraftFacts, Baseline]`、`collect()`、`_Point.includes` 和 `build_report(facts: DraftFacts, baseline: Baseline) -> GapReport`。
- Produces: `document_source.read_ledger(asset_id: UUID) -> Ledger`。`activation_consistency._checked_pair(asset_id: UUID, *, with_ledger: bool) -> tuple[GapReport, Ledger | None]`。原 `_checked_gaps(asset_id: UUID) -> GapReport` 仅用关闭扩展的分支。此任务直接验证内部受校验路径，事务入口由任务 8 提供。

- [x] **Step 1** 参照 [EvidenceTests](../../../apps/maintenance/tests/test_activation_consistency.py) 在本连接保存点内临时变更再回滚。包装实际调用处的 `read_ledger` 和 `_read_once`。只改型号、厂家、时间戳或共有字段，分别测稳定、一次漂移、两次漂移、第一次台账漂移第二次计划漂移。另测只改配置计数或末记录、复核、模板现行版、轮次决定或载荷，稳定损坏保留诊断。
- [x] **Step 2** 关闭扩展时将 `read_ledger` 设为调用即失败，复验旧接口的返回类型、错误码及重读上限。每次取得的专用台账与报告的 UUID、设备编号及名称逐一比对。

```python
def test_f5_compare_used_ledger_even_when_endpoints_agree(self):
    assert seen_models == ["X","Y","X","X","X","X"]
    assert seen_makers == ["甲","乙","甲","甲","甲","甲"]
    assert attempts == 2 and stable_ledger.model == "X" and gaps == fresh_gaps
def test_one_budget_across_both_sources(self):
    assert (attempts, error.code) == (2,"documents_changed")
    assert error.messages == ["读取期间设备台账或计划资料已发生变化，请刷新后重新预检。"]
def test_damage_is_not_churn(self):
    assert (attempts, report.comparison.extent) == (1,"无法对照")
    assert report.simulation.snapshot is None
def test_legacy_path_never_reads_ledger(self):
    assert ledger_calls == 0 and old_code == "activation_gaps_changed" and old_attempts == 2
```

- [x] **Step 3** 跑 `p19_tests document_consistency`，先观察联合读取缺失，后验证仅比较首尾、忽略中间值或分层重试的实现会失败。
- [x] **Step 4** 在 `document_source.py` 一次投影六项原值，不返回 ORM 对象。沿用已有 UUID 验证及 `asset_not_found`。在 `activation_consistency.py` 提取原两次尝试循环，保留 `_read_once` 与旧包装函数的签名。启用时单次次序为“前置计划坐标及台账 → 收集实际计划证据及实际台账 → 后置计划坐标及台账”。返回中间实际台账，逐字段比较三份值和共有字段。关闭时无额外 SQL，保留旧异常消息与代码。
- [x] **Step 5** 同一循环内保留 `before.includes`、损坏时额外 `_read_facts` 复验、尾记录和历史模板、快照载荷及 `before == after`。发现不一致丢弃全部本次证据。第二次仍变抛规定 `ValidationError`，不把稳定损坏或数据库错误笼统改成重试。禁止先调 `consistent_gaps` 再补查台账。
- [x] **Step 6** 跑 `p19_tests document_consistency activation_consistency activation_service asset_plan_calendar asset_plan_roster simulation_snapshot`。SQLite 仅允许已知的 PostgreSQL 专属跳过。任务 8 在 PostgreSQL 复跑。旧调用无新查询，临时值不能出现在最终证据中。
- [x] **Step 7** 提交 `p19_commit "Check ledger and activation evidence in one bounded read" document_source.py activation_consistency.py tests/test_document_consistency.py`。

### Task 8: 接通双库事务边界并证明真实交错提交（D18、F5）

**Files:** 修改 `activation_consistency.py`，新建 `tests/test_document_transactions.py`、`tests/test_document_races.py`。

**Interfaces:**
- Consumes: `_checked_pair(asset_id: UUID, *, with_ledger: bool) -> tuple[GapReport, Ledger | None]`、`read_ledger(asset_id: UUID) -> Ledger`、原 [consistent_read(asset_id, *, number, read)](../../../apps/maintenance/simulation_consistency.py)。
- Produces: `activation_consistency.consistent_document_source(asset_id: UUID) -> tuple[GapReport, Ledger]`。测试使用 `TransactionTestCase`，仅真实 PostgreSQL 交错提交及设置检查按数据库厂商跳过。

- [x] **Step 1** 参照 [TransactionTests](../../../apps/maintenance/tests/test_activation_consistency.py) 在独立、已有 `atomic()`、手动关闭自动提交下观察每次 SELECT 的实际事务、隔离级别、只读标志、调用前后自动提交及调用方未提交值。验证调用方可自行回滚。SQLite 检查原生 `in_transaction`，包括手动模式下此前未执行写入的情况。
- [x] **Step 2** 参照 [RosterRaces.check_views](../../../apps/maintenance/tests/test_roster_races.py)，在三模式中用 [interleave(read, write, needle)](../../../apps/maintenance/tests/test_simulation_read_races.py) 做一次真实提交。按 [GapRaces](../../../apps/maintenance/tests/test_activation_races.py) 和 [ConcurrentReadTests](../../../apps/maintenance/tests/test_readiness_races.py) 分别变更稿、复核、维护或点检批、豁免、模板、送审、决定和台账。针对此前已读取的表选 SELECT，写后必须能观察新值，比较完整缺口和专用台账二元组。
- [x] **Step 3** F5 多次提交另写本测试内的同步夹具。外层和手动事务确认 `READ COMMITTED`，单工作线程用独立连接在每个指定读点前完成提交。包裹实际 `read_ledger`，第一次前置读出 X 后提交 Y，中间读出 Y 后恢复 X，厂家同理。用 `Asset.objects.filter(pk=pk).update(...)` 仅改目标字段，每次确认更新 1 行且时间戳未变。第二次分别稳定、重演切换、仅在该次计划前置点后提交送审。计数真实 `_read_once`，捕获每次实际值。写线程限锁 5 秒、语句 10 秒、等待 20 秒，超时或未命中即失败，始终回传异常、关闭线程连接并恢复调用方状态。禁止以 sleep 或同连接回滚替代。

```python
def test_actual_transactions_belong_to_caller(self):
    assert selected and all(selected) and previous_settings == final_settings
    assert inside_value == "临时值" and after_rollback == original
def test_standalone_snapshot(self):
    assert observed == [("repeatable read","on")]
    assert during == before and fresh != before
def test_commits_in_three_modes(self):
    assert before != fresh
    assert during == (before if self.mode == "standalone" else fresh)
def test_f5_aba_and_submission_across_two_attempts(self):
    assert attempts == 2 and values == [a,b,a,a,a,a] and timestamps == {original_stamp}
    assert pair == fresh and pair[1] == before[1]
    assert (both_churn.code, mixed_churn.code) == ("documents_changed","documents_changed")
    assert retry_counts == (2,2)
def test_only_submission_changes(self):
    assert before[0].simulation.state == "未模拟送审" and fresh[0].simulation.state == "待审"
    assert before[1] == fresh[1] and before[0].current == fresh[0].current
```

- [x] **Step 4** 跑 `p19_tests document_transactions`，再按文末启动并核验私有实例，跑 `p19_pg_tests document_transactions document_races`，新入口缺失或事务路由错误应红。真实并发红灯必须来自 PostgreSQL。已由任务 7 满足的行为保留为独立回归。
- [x] **Step 5** 在 `activation_consistency.py` 路由。PostgreSQL 已有事务或非自动提交，直接调用开启台账的 `_checked_pair`，不套第二个校验循环。其余模式把 `_read_once`、`build_report` 和 `read_ledger` 一起放入局部回调 `read_pair() -> tuple[GapReport, Ledger]`，交给 `consistent_read(asset_id, number=None, read=read_pair)`，在返回前确认共有字段一致。独立 PostgreSQL 为只读可重复读。SQLite 复用原实际事务，避免调用方事务被提交。全程不改变旧入口行为。
- [x] **Step 6** 原标签复跑，再跑 `p19_pg_tests document_consistency document_transactions document_races activation_consistency activation_races roster_races`，要求零失败、零跳过，记录各模式与重试次数。按文末停机，不遗留实例。
- [x] **Step 7** 提交 `p19_commit "Read document evidence in the caller or standalone snapshot" activation_consistency.py tests/test_document_transactions.py tests/test_document_races.py`。

### Task 9: 交付只读入口并锁定旧服务与快照契约（D01、D02、D15–D18、F5）

**Files:** 新建 `asset_plan_documents.py`、`tests/test_asset_plan_documents.py`。

**Interfaces:**
- Consumes: `prepare_documents(candidate: DocumentList) -> Prepared`、`analyze_pages(data: Prepared) -> Catalog`、`consistent_document_source(asset_id: UUID) -> tuple[GapReport, Ledger]`、`build_document_report(catalog: Catalog, gaps: GapReport, ledger: Ledger) -> DocumentReport`。
- Produces: `preflight_plan_documents(asset_id: UUID, *, candidate: DocumentList) -> DocumentReport`。模块只导出 `DocumentList, DocumentRow, DocumentReport, preflight_plan_documents`。

- [x] **Step 1** 用任务 4 夹具复现 D01。再按 [ServiceTests.check_state](../../../apps/maintenance/tests/test_asset_plan_roster.py) 走未模拟送审、待审、退回、解锁后修改、模拟核对完成、不可原样重送。待审期间让一个模板生效替代，检查先退回、另建稿提示及旧锁。无效设备测字符串 UUID 和陌生 UUID。传入不存在的设备不返回任何报告。无稿、无相关项、未知范围各自验证。覆盖错误位置参数、额外 `draft_number / round / manufacturer / selected_rows / force / verified`，错误清单外形应在 SQL 前失败。
- [x] **Step 2** 在 `TestCase` 内用 [ReadOnly](../../../apps/maintenance/tests/test_activation_service.py) 的 `counts / assert_frozen` 和 `CaptureQueriesContext` 比较查询前后状态。旧缺口、日历、班表、送审准备、历史和计划及工单计数分别留快照。沿用 `ReadOnly.check_read` 的 SQL 检查方法，单独捕获新入口的语句。用 `seed_round` 留下第 1 版载荷和摘要，再改变当前台账。核对历史原值、字段集、编码和损坏拒绝。不能只验新编码自解码。
- [x] **Step 3** 对 0、2、200 行候选和一项或两项共页的计划分别比较同一稿直接读源的 SQL 数。在两次业务读取之间以及返回后修改调用方行列表、机型列表，验证只固定一次清单。在调用处包装 `consistent_document_source`，用任务 7 的真实 `_checked_pair` 强制漂移场景验证入口不会吞错、额外重试或组装部分报告。

```python
def test_public_m03_and_no_override(self):
    assert (before.ledger.model, after.ledger.model) == ("示例","X")
    assert (before.lines[0].primary, after.lines[0].primary) == ("inapplicable","match")
    assert before.gaps.current.counts == after.gaps.current.counts == (0,11,4)
    assert before.lines[0].location.page.groups[0].positions == (1,)
    assert codes == ["asset_not_found","asset_not_found"]
    with self.assertRaises(TypeError):
        read(pk, candidate=doc01(), force=True)
def test_state_and_legacy_contracts(self):
    assert previous == following and actual.gaps == previous_gaps
    assert pending_edit_codes == ("simulation_locked","simulation_locked")
    assert "simulation_unchanged" in returned.blockers and edited.changed
    assert not stale.lines and stale.gaps.current.reference and "退回" in stale.gaps.simulation.notice
    assert payload["format"] == 1 and set(payload["header"]["asset"]) == {"id","asset_code","name"}
    assert pack(unpack(payload, digest)) == (payload, digest) and old_payload == payload
    assert corrupted_code == "simulation_snapshot_invalid"
def test_query_cost_and_frozen_evidence(self):
    assert query_counts == [direct_count] * 3 and old_ledger_calls == 0
    assert preparations == analyses == source_calls == 1
    assert normalized_business_sql and all(sql.startswith("SELECT ") for sql in normalized_business_sql)
    for sql in normalized_business_sql:
        self.assertNotRegex(sql, r"FOR (NO KEY UPDATE|KEY SHARE|UPDATE|SHARE)\b")
    with self.assertNumQueries(0):
        self.assert_frozen(report)
        assert asdict(report) == saved_copy
def test_f5_no_second_budget_or_mutable_candidate(self):
    assert prepared_count == 1 and retried.catalog.data == original_data
    assert (attempts, error.code, report_calls) == (2,"documents_changed",0)
```

- [x] **Step 4** 跑 `p19_tests asset_plan_documents`，预期新入口缺失、读取次数超限或报告持有可变对象时红灯。旧查询与历史格式是保护性断言。
- [x] **Step 5** 在 `asset_plan_documents.py` 按消费接口顺序连接四个调用，先固定输入，再读取业务资料，最后纯内存组装。不得在入口追加查库、重试、修复或授权逻辑。复用原有错误传播与外部依赖。
- [x] **Step 6** 复跑 `p19_tests asset_plan_documents activation_service asset_plan_calendar asset_plan_roster simulation_snapshot simulation_edits simulation_preparation`。按文末执行新增双库专项。检查旧接口参数、错误和输出无变化，台账变化只影响下一次查询，待审仍锁定，遍历和复制不访问数据库。
- [x] **Step 7** 提交 `p19_commit "Expose read-only manufacturer document preflight for the latest draft" asset_plan_documents.py tests/test_asset_plan_documents.py`。

## 双库验证和整分支独立审查

这些步骤只在实施获批后执行。任务 8、9 专项和最终全量各自使用新私有实例。启动、核验、测试、停机分开。任一步失败停止后续测试，仍检查是否已启动并停机。禁止连接默认业务实例。测试输出和临时目录留在仓库外。

**启动。** 预期 `server started`。临时目录只允许当前用户访问，实例只监听本目录的 Unix 套接字。

```sh
PG_BIN=/opt/homebrew/opt/postgresql@16/bin
P19_DIR=$(mktemp -d /private/tmp/tpm-p19-db.XXXXXXXX) &&
test -n "$P19_DIR" && test -d "$P19_DIR" &&
"$PG_BIN/initdb" -D "$P19_DIR/data" -U "$(id -un)" -A trust -E UTF8 --locale=C &&
"$PG_BIN/pg_ctl" -D "$P19_DIR/data" -l "$P19_DIR/server.log" -o "-h '' -k $P19_DIR -p 55599" -w start
```

**核验。** 只建私有空库。每次运行 Django 前验证路径、端口、用户名、数据库名、本地套接字及 PostgreSQL 主版本。预期 `System check identified no issues`。

```sh
export DB_HOST="$P19_DIR" DB_PORT=55599 DB_USER="$(id -un)" DB_NAME=tpm_p19 DB_PASSWORD="" ALLOWED_HOSTS=testserver,example.test
p19_pg() {
  local actual
  test -n "$P19_DIR" && test "$DB_HOST" = "$P19_DIR" && test "$DB_PORT" = 55599 &&
    test "$DB_USER" = "$(id -un)" && test "$DB_NAME" = tpm_p19 && test -S "$P19_DIR/.s.PGSQL.55599" || return 1
  actual=$("$PG_BIN/psql" -XAt -v ON_ERROR_STOP=1 -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -c "SELECT current_database(), current_user, current_setting('data_directory'), inet_server_addr() IS NULL, current_setting('server_version_num')::int / 10000") || return 1
  test "$actual" = "tpm_p19|$DB_USER|$P19_DIR/data|t|16" &&
    "$PY" manage.py "$@" --settings=config.settings
}
p19_pg_tests() {
  local part
  local -a labels
  labels=()
  for part in "$@"; do labels+=("apps.maintenance.tests.test_${part}"); done
  p19_pg test -v 2 "${labels[@]}"
}
test -n "$P19_DIR" && test -S "$P19_DIR/.s.PGSQL.55599" &&
"$PG_BIN/createdb" -h "$P19_DIR" -p 55599 -U "$DB_USER" tpm_p19 &&
p19_pg check
```

**专项。** 任务 8 执行该任务内命令。任务 9 跑以下十个新增模块，SQLite 仅允许跳过真实 PostgreSQL 专属用例，PostgreSQL 全部实际通过。

```sh
P19_MODULES=(document_input document_pages document_lookup document_items document_compare document_report document_consistency document_transactions document_races asset_plan_documents)
p19_tests "${P19_MODULES[@]}" && p19_pg_tests "${P19_MODULES[@]}"
```

**停机。** 各轮结束独立执行，核实 `server stopped`、PID 文件及套接字消失。启动异常时也须检查本临时目录，不能对未核实的实例操作。

```sh
test -n "$P19_DIR" && test -d "$P19_DIR/data" &&
"$PG_BIN/pg_ctl" -D "$P19_DIR/data" -m fast -w stop &&
test ! -f "$P19_DIR/data/postmaster.pid" && test ! -S "$P19_DIR/.s.PGSQL.55599"
```

**九项结束后的验收顺序**

- [x] 核实 `git status -sb`、`git log --oneline f3aa1f4..HEAD` 和 `git diff --stat 700216e HEAD`。交由未参与实施的独立审查者对照设计全文、D01–D18、F1–F5 审查整分支，特别复现跨厂家误选、局部损坏、单侧负面证据和中间值漂移。记录提交范围、位置、最小反例、严重度与影响。
- [x] 对每个确认的问题先补失败回归，再最小修复、复跑和单独提交，复核修订处及受影响用例。检查 `git diff --exit-code 700216e HEAD -- apps/maintenance/asset_plan_selection.py apps/maintenance/simulation_snapshot.py apps/maintenance/asset_plan_activation_gaps.py apps/maintenance/asset_plan_calendar.py apps/maintenance/asset_plan_roster.py` 无差异，复查共用读取仅有约定扩展。
- [x] 锁定修复后干净提交，记录 `git rev-parse HEAD`。重新启动、核验私有实例，执行下列全量验收。即使失败也独立停机。两库使用同一提交，系统检查零问题、迁移均 `No changes detected`、测试均 `OK`，禁止通过切换测试设置规避失败。

```sh
./scripts/codex-check && git diff --check 700216e HEAD &&
"$PY" manage.py check --settings=config.test_settings &&
"$PY" manage.py makemigrations --check --dry-run --settings=config.test_settings &&
p19_tests > "$P19_DIR/sqlite.log" 2>&1 &&
p19_pg check && p19_pg makemigrations --check --dry-run &&
p19_pg_tests > "$P19_DIR/postgresql.log" 2>&1
```

- [x] 核对两份 `-v 2` 日志的完整测试名、总数、通过数、跳过名称和原因、耗时及退出码。两库发现集合相同、失败和错误均为零、无共同跳过，新增并发必须在 PostgreSQL 实跑。以第十八阶段的 1,270 项作防漏参照，按实际新增用例解释差额。逐项关联 D01–D18 和 F1–F5 证据。未能验证或审查未解决的项目保持开放。
- [x] 记录每轮停机结果、每项红绿证据、实施提交、审查与修复、双库结论及现场待核事项。只更新本计划、`STATUS.md`、[Task 12 待办](2026-11-30-equipment-maintenance-backlog.md)，跑 `./scripts/codex-check` 和 `git diff --check`，仅按路径提交记录。保留本地分支和工作树，提交用户验收，不推送或合并。

## 实施与验收记录

### 逐项 TDD 和独立审查

以用户批准的 `af8dfac` 为实施起点。方案 A 每项使用独立实施者和另一位审查者，逐项核对需求和代码质量。下表为当时复跑结果。专项与回归有重叠，不相加作为全量用例数。命令、模块及精确输入见相应任务。

| 任务及本地提交 | 先观察到的失败 | 修复后回归及审查结论 |
| --- | --- | --- |
| T1 `d29c57b`、`297e35c` | 输入契约缺失，修改调用方列表污染了原值。审查再现同一子列表被反复复制 | 冻结时复用相同容器，截断循环。输入与班表输入 11/11，专项复审通过 |
| T2 `75412aa` | 同来源副本未归组，Z 的正反声明丢失 | 输入和页面 9/9。F1 四行 24 种、六行 720 种排列均核对原行及统计，F2 坏成员补正后才计重复，审查通过 |
| T3 `f1a5a01` | 问题行影响 X 时仍判适用，完整清单受损时仍排除 Y | 查找和页面 9/9。异厂缺页的归属风险与本型号干扰分列，审查通过 |
| T4 `0f0eb45` | 只缺底层时漏报待选，无稿、损坏或换版时误报已知总数 | 六模块 52/52。保留同页各项目和各自依赖，选取零查询，审查通过 |
| T5 `f083fdc` | 被型号差异遮蔽了冲突，双厂同页误判相符，缺失次要问题 | 三模块 19/19。F3 不代选厂家，F4 换侧仍保留另一型号的不适用，审查通过 |
| T6 `e610a44` | 双项目综合问题索引为空，五种质量样例均被判为正常 | 五模块 48/48。按 T2、T4 审查建议追加“5 行中 4 行涉及问题”和两种单侧损坏的对照，审查通过 |
| T7 `1ffcbf2` | 首尾一致时漏检六类中间变化 | 联合读取 13/13，SQLite 六模块 43 通过、1 项 PostgreSQL 专属跳过。保留旧短路和错误语义，审查通过 |
| T8 `7806811` | 事务入口缺失，补入后共有字段不一致时未拒绝 | SQLite 4/4，PostgreSQL 43/43，含 27 项单次及 12 项多次交错提交。六模块 90/90，审查通过 |
| T9 `d275119` | 公开服务缺失，M03 无法通过入口试核 | 入口与旧接口回归 50/50。新增十模块 PostgreSQL 105/105，SQLite 66 通过、39 项真实并发跳过。只读及接口兼容审查通过 |

T8 使用独立实例 `/private/tmp/tpm-p19-db.ovgd2Qd0`，T9 使用 `/private/tmp/tpm-p19-db.sjOzLWuZ`。每次先核实私有套接字、库、用户、数据目录及 PostgreSQL 16.15，再使用合成数据。两轮均已停机，分别确认 PID 文件和套接字消失。

### 整分支独立审查与复核

审查范围 `700216e..d275119`，覆盖 24 个文件。未发现严重问题，4 项重要、3 项轻微。下列七次本地提交后，另一位独立审查者仅复核 `d275119..861e00f`，逐项确认已解决，未发现新增问题。T2 与 T4 审查时留下的测试建议已在 T6 验证。没有搁置的审查发现。下表位置相对 `apps/maintenance/`，以 `d275119` 为准。

| 级别 | 审查位置 | 反例、修复及回归 | 提交 |
| --- | --- | --- | --- |
| 重要 | `document_report.py:99–103,120–125` | 甲厂负面声明受异常干扰，乙厂支持时，旧文本仍判甲厂不适用。改为按厂家和型号暂缓结论，保留可信正反行、未署名组及坏成员位置。相关 SQLite 49/49 | `cb1070a` |
| 重要 | `document_compare.py:124–131`、`document_report.py:156–160` | 坏表头遮蔽了 M03 已知缺页。继续禁止试核，在问题索引和计数中独立列引用缺失，待重确认旧参数除外。SQLite 60/60 | `2d39dc7` |
| 重要 | `document_input.py:96–97` | 不可用对象的类型名可能持有自定义字符串。只保留内建字符串，验证不调用自定义复制或转换。SQLite 12/12 | `363c3c2` |
| 重要 | `tests/test_document_races.py:113–119,149–233` | 补只改型号或只改制造商、更新时间不动的独立提交用例，直接验证旧快照和下次新值。三模式 6/6，PostgreSQL 六模块 96/96 | `c529447` |
| 轻微 | `document_report.py:104–107` | 仅有可能涉及的残缺行时，保留结构化未命中级别，撤掉确定缺页措辞。SQLite 51/51 | `affd3cf` |
| 轻微 | `document_input.py:71–98` | 600 层畸形嵌套或反复共享的非法输入可能无法复制。安全标记保留字段、位置和类型，验证 10,003 个型号位置不丢。SQLite 32/32 | `a8de6c9` |
| 轻微 | `document_compare.py:39–52,93–102` | 两家各一组重复曾被合成四行同一声明。分组列出原位置，项目按问题代码计一次。SQLite 62/62 | `861e00f` |

F5 新增的两项独立事务回归首次即通过。将测试扩至外层和手动事务时，首轮四例失败。原交错点早于首份专用台账读取，单次即可读到一致的新值。修正夹具，让写入发生在专用台账首次读取后，再验证完整重读。独立事务仍在共有字段读取与专用台账投影之间提交。两轮私有实例 `/private/tmp/tpm-p19-db.To64uKJ4`、`/private/tmp/tpm-p19-db.Mn7TijFt` 均核实停机，PID 文件与套接字已消失。

### 核对边界

- D01 以独立内存库复查设备 A 第 2 稿 M03。只改台账型号“示例”为 X 后，本次结论从不适用变为相符，V2 始终仅为追溯线索。旧报告可复制且不变。整稿正式缺口始终为 (0, 11, 4)，M03 的厂家文件、日历、排班和跨夜归属四条仍在。
- D11、F3 分别测试第 21–25 行再合并核对，分开记录文件归属与机型声明干扰。端到端复查异厂资料只部分列 Y，缺页、补同页和补异页依次为可能干扰、身份歧义和相符，歧义页数依次为 0、1、0。
- 异常嵌套序列冻结上限为 32 层及 4,096 个展开计量单位。超限值改用不可用标记，详细原值需回查来源。有效文本、逐页记录数和型号列表位置无此限制。
- 计划历史依赖现有服务只追加和版本单调约束。特权绕过服务原位修改并恢复历史参数时，中间值可能被读取。此类篡改不在并发保证内。台账型号和厂家是可变字段，另行验证前、中、后三组实际值。原查询入口、AssetRef 及第 1 版快照代码与 `700216e` 无差异。
- 原始厂家文件、铭牌及品牌或部件关系仍须现场核实。未接触业务库，未增加生产依赖或迁移。候选预检不能批准、生效或派工。

### 场景实测索引

下列为每项验收的代表用例。各任务还覆盖上述输入变体。测试名按本轮实际执行清单核对。

| 场景 | 回归入口 | 实际通过的数据库 |
| --- | --- | --- |
| D01 | [test_public_m03_reflects_new_ledger](../../../apps/maintenance/tests/test_asset_plan_documents.py) | SQLite、PostgreSQL |
| D02 | [test_unusable_header_and_empty_list_are_distinct](../../../apps/maintenance/tests/test_asset_plan_documents.py) | SQLite、PostgreSQL |
| D03 | [test_positions_and_all_bad_fields](../../../apps/maintenance/tests/test_document_input.py) | SQLite、PostgreSQL |
| D04 | [test_joint_key_and_literal_model](../../../apps/maintenance/tests/test_document_lookup.py) | SQLite、PostgreSQL |
| D05 | [test_joint_key_and_literal_model](../../../apps/maintenance/tests/test_document_lookup.py) | SQLite、PostgreSQL |
| D06 | [test_three_kinds_inside_outside](../../../apps/maintenance/tests/test_document_pages.py) | SQLite、PostgreSQL |
| D07 | [test_sources_are_not_votes](../../../apps/maintenance/tests/test_document_pages.py) | SQLite、PostgreSQL |
| D08 | [test_f1_all_orders_keep_each_claim](../../../apps/maintenance/tests/test_document_pages.py) | SQLite、PostgreSQL |
| D09 | [test_f3_no_automatic_manufacturer_selection](../../../apps/maintenance/tests/test_document_compare.py) | SQLite、PostgreSQL |
| D10 | [test_f3_identity_is_independent_of_model_claims](../../../apps/maintenance/tests/test_document_lookup.py) | SQLite、PostgreSQL |
| D11 | [test_only_possible_rows_can_interfere](../../../apps/maintenance/tests/test_document_lookup.py) | SQLite、PostgreSQL |
| D12 | [test_model_pairs_and_missing_fields](../../../apps/maintenance/tests/test_document_compare.py) | SQLite、PostgreSQL |
| D13 | [test_one_item_many_findings](../../../apps/maintenance/tests/test_document_report.py) | SQLite、PostgreSQL |
| D14 | [test_underlying_and_external_checks](../../../apps/maintenance/tests/test_document_items.py) | SQLite、PostgreSQL |
| D15 | [test_state_and_legacy_contracts](../../../apps/maintenance/tests/test_asset_plan_documents.py) | SQLite、PostgreSQL |
| D16 | [test_partial_current_keeps_verified_inspection](../../../apps/maintenance/tests/test_document_report.py) | SQLite、PostgreSQL |
| D17 | [test_query_cost_and_frozen_evidence](../../../apps/maintenance/tests/test_asset_plan_documents.py) | SQLite、PostgreSQL |
| D18 | [test_manual_can_read_before_first_write_and_rollback](../../../apps/maintenance/tests/test_document_transactions.py) | SQLite、PostgreSQL |
| F1 | [test_f1_all_orders_keep_each_claim](../../../apps/maintenance/tests/test_document_pages.py) | SQLite、PostgreSQL |
| F2 | [test_f2_complete_list_cannot_disprove_y_until_repaired](../../../apps/maintenance/tests/test_document_lookup.py) | SQLite、PostgreSQL |
| F3 | [test_f3_identity_is_independent_of_model_claims](../../../apps/maintenance/tests/test_document_lookup.py) | SQLite、PostgreSQL |
| F4 | [test_f4_conflict_follows_the_model](../../../apps/maintenance/tests/test_document_compare.py) | SQLite、PostgreSQL |
| F5 | [test_f5_model_then_submission](../../../apps/maintenance/tests/test_document_races.py) | PostgreSQL 独立连接 |

### 双库全量验收

2026-12-21（纽约），在同一干净提交 `861e00f85d7614d6f32f072ba9f135ee45a073d5` 按上文顺序运行。两套完整测试命令均退出 0。两库 Django 系统检查均为零问题，迁移预检均返回 `No changes detected`。仓库检查和 `git diff --check 700216e HEAD` 通过。

| 数据库 | 发现 | 通过 | 跳过 | 失败 | 错误 | 测试耗时 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| SQLite 内存库 | 1,387 | 1,181 | 206 | 0 | 0 | 90.255 秒 |
| PostgreSQL 16.15 | 1,387 | 1,386 | 1 | 0 | 0 | 198.313 秒 |

- 逐一比对两份详细日志，测试全名集合完全一致。SQLite 只跳过 PostgreSQL 专属测试，PostgreSQL 只跳过 SQLite 专属保护测试。没有共同跳过，每项至少在一个库实际通过。
- 基线 `700216e` 的 1,270 个测试全名均保留。新增 117 项中，72 项在两库通过，45 项在 PostgreSQL 独立连接中通过，含 33 项单次提交、12 项多次交错提交。按模块复核，输入 6、页面 5、查找 4、项目 6、核对 9、报告 15、一致性 13、事务 4、并发 45、公开入口 10。
- PostgreSQL 使用专用目录 `/private/tmp/tpm-p19-db.N337rh0S`、本机私有套接字、端口 `55599`、基础库 `tpm_p19`。运行前核验库名、用户、数据目录、连接方式和主版本。完成后测试库已销毁，`pg_ctl` 确认停机，PID 15008、PID 文件及套接字均已核实消失。
- 本地分支 `codex/task12-phase-nineteen` 与独立工作树保留，等待用户审定。未推送、开 PR 或合并。

<details>
<summary>逐项跳过记录（数据库、原因、测试全名）</summary>

```text
SQLite	'PostgreSQL constraint identity'	apps.assets.tests.test_asset_approval_import_run.AssetApprovalImportRunImmutabilityTests.test_raw_inserts_hit_the_named_constraints_not_a_missing_timestamp
SQLite	'PostgreSQL transaction coverage'	apps.assets.tests.test_controlled_asset_import_apply.ControlledAssetImportTransactionTests.test_apply_creates_exact_assets_snapshots_and_run
SQLite	'PostgreSQL transaction coverage'	apps.assets.tests.test_controlled_asset_import_apply.ControlledAssetImportTransactionTests.test_apply_rejects_an_outer_transaction
SQLite	'PostgreSQL transaction coverage'	apps.assets.tests.test_controlled_asset_import_apply.ControlledAssetImportTransactionTests.test_apply_rolls_back_at_each_write_boundary
SQLite	'PostgreSQL transaction coverage'	apps.assets.tests.test_controlled_asset_import_apply.ControlledAssetImportTransactionTests.test_object_preparation_does_not_query_the_default_alias
SQLite	'PostgreSQL concurrency coverage'	apps.assets.tests.test_controlled_asset_import_postgresql.ControlledAssetImportPostgreSQLTests.test_concurrent_same_plan_serializes_to_one_commit
SQLite	'PostgreSQL concurrency coverage'	apps.assets.tests.test_controlled_asset_import_postgresql.ControlledAssetImportPostgreSQLTests.test_real_apply_command_commits_synthetic_plan
SQLite	'PostgreSQL concurrency coverage'	apps.assets.tests.test_controlled_asset_import_postgresql.ControlledAssetImportPostgreSQLTests.test_unrelated_writer_waits_for_import_lock_then_succeeds
SQLite	'PostgreSQL row locking'	apps.assets.tests.test_views.ConcurrentAssetEditTests.test_only_one_editor_can_commit_the_same_version
SQLite	'PostgreSQL snapshot settings'	apps.maintenance.tests.test_activation_consistency.TransactionTests.test_standalone_postgres
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_activation_races.GapRaces.test_decision
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_activation_races.GapRaces.test_draft
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_activation_races.GapRaces.test_edit
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_activation_races.GapRaces.test_removed_template
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_activation_races.GapRaces.test_submit
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_activation_races.ManualGapRaces.test_decision
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_activation_races.ManualGapRaces.test_draft
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_activation_races.ManualGapRaces.test_edit
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_activation_races.ManualGapRaces.test_removed_template
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_activation_races.ManualGapRaces.test_submit
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_activation_races.OuterGapRaces.test_decision
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_activation_races.OuterGapRaces.test_draft
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_activation_races.OuterGapRaces.test_edit
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_activation_races.OuterGapRaces.test_removed_template
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_activation_races.OuterGapRaces.test_submit
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_asset_plan_applicability_races.ApplicabilityRaceTests.test_approval_wins_before_review
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_asset_plan_applicability_races.ApplicabilityRaceTests.test_concurrent_different_items_share_one_revision
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_asset_plan_applicability_races.ApplicabilityRaceTests.test_concurrent_first_reviews
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_asset_plan_applicability_races.ApplicabilityRaceTests.test_new_draft_first_rejects_old_review
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_asset_plan_applicability_races.ApplicabilityRaceTests.test_review_first_stays_on_previous_draft
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_asset_plan_applicability_races.ApplicabilityRaceTests.test_review_wins_before_approval
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_asset_plan_draft_races.DraftRaceTests.test_approval_wins_before_save
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_asset_plan_draft_races.DraftRaceTests.test_concurrent_first_saves
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_asset_plan_draft_races.DraftRaceTests.test_concurrent_revisions
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_asset_plan_draft_races.DraftRaceTests.test_opposite_template_orders_on_separate_assets
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_asset_plan_draft_races.DraftRaceTests.test_removed_template_is_locked_until_revision_commit
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_asset_plan_draft_races.DraftRaceTests.test_save_wins_before_approval
SQLite	'PostgreSQL concurrency'	apps.maintenance.tests.test_asset_plan_selection_races.SelectionRaces.test_comparison_replaced_before_final_check
SQLite	'PostgreSQL concurrency'	apps.maintenance.tests.test_asset_plan_selection_races.SelectionRaces.test_selected_replaced_before_final_check
SQLite	'PostgreSQL concurrent calendar preflight'	apps.maintenance.tests.test_calendar_races.CalendarRaces.test_current_template_changes
SQLite	'PostgreSQL concurrent calendar preflight'	apps.maintenance.tests.test_calendar_races.CalendarRaces.test_new_draft
SQLite	'PostgreSQL concurrent calendar preflight'	apps.maintenance.tests.test_calendar_races.CalendarRaces.test_transaction_views
SQLite	'PostgreSQL concurrent calendar preflight'	apps.maintenance.tests.test_calendar_races.ManualCalendarRaces.test_current_template_changes
SQLite	'PostgreSQL concurrent calendar preflight'	apps.maintenance.tests.test_calendar_races.ManualCalendarRaces.test_new_draft
SQLite	'PostgreSQL concurrent calendar preflight'	apps.maintenance.tests.test_calendar_races.ManualCalendarRaces.test_transaction_views
SQLite	'PostgreSQL concurrent calendar preflight'	apps.maintenance.tests.test_calendar_races.OuterCalendarRaces.test_current_template_changes
SQLite	'PostgreSQL concurrent calendar preflight'	apps.maintenance.tests.test_calendar_races.OuterCalendarRaces.test_new_draft
SQLite	'PostgreSQL concurrent calendar preflight'	apps.maintenance.tests.test_calendar_races.OuterCalendarRaces.test_transaction_views
SQLite	'PostgreSQL concurrency'	apps.maintenance.tests.test_catalog_adjudication_races.AdjudicationRaces.test_finding_vs_engineering
SQLite	'PostgreSQL concurrency'	apps.maintenance.tests.test_catalog_adjudication_races.AdjudicationRaces.test_first_approval_race
SQLite	'PostgreSQL concurrency'	apps.maintenance.tests.test_catalog_adjudication_races.AdjudicationRaces.test_opposite_findings
SQLite	'PostgreSQL concurrency'	apps.maintenance.tests.test_catalog_reviews.ConcurrentReviewTests.test_competing_business_decisions
SQLite	'PostgreSQL concurrency'	apps.maintenance.tests.test_catalog_reviews.ConcurrentReviewTests.test_concurrent_workers_bound_database_waits
SQLite	'PostgreSQL concurrency'	apps.maintenance.tests.test_catalog_reviews.ConcurrentReviewTests.test_double_submission
SQLite	'PostgreSQL concurrency'	apps.maintenance.tests.test_catalog_versions.ConcurrentRegistrationTests.test_concurrent_registration
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.DocumentRaces.test_decision
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.DocumentRaces.test_draft
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.DocumentRaces.test_exemption
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.DocumentRaces.test_f5_only_manufacturer_changes
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.DocumentRaces.test_f5_only_model_changes
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.DocumentRaces.test_inspection_batch
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.DocumentRaces.test_ledger
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.DocumentRaces.test_maintenance_batch
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.DocumentRaces.test_only_submission_changes
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.DocumentRaces.test_review
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.DocumentRaces.test_template
SQLite	'PostgreSQL interleaved commits'	apps.maintenance.tests.test_document_races.ManualDocumentABA.test_f5_manufacturer_recovers
SQLite	'PostgreSQL interleaved commits'	apps.maintenance.tests.test_document_races.ManualDocumentABA.test_f5_manufacturer_repeats
SQLite	'PostgreSQL interleaved commits'	apps.maintenance.tests.test_document_races.ManualDocumentABA.test_f5_manufacturer_then_submission
SQLite	'PostgreSQL interleaved commits'	apps.maintenance.tests.test_document_races.ManualDocumentABA.test_f5_model_recovers
SQLite	'PostgreSQL interleaved commits'	apps.maintenance.tests.test_document_races.ManualDocumentABA.test_f5_model_repeats
SQLite	'PostgreSQL interleaved commits'	apps.maintenance.tests.test_document_races.ManualDocumentABA.test_f5_model_then_submission
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.ManualDocumentRaces.test_decision
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.ManualDocumentRaces.test_draft
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.ManualDocumentRaces.test_exemption
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.ManualDocumentRaces.test_f5_only_manufacturer_changes
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.ManualDocumentRaces.test_f5_only_model_changes
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.ManualDocumentRaces.test_inspection_batch
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.ManualDocumentRaces.test_ledger
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.ManualDocumentRaces.test_maintenance_batch
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.ManualDocumentRaces.test_only_submission_changes
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.ManualDocumentRaces.test_review
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.ManualDocumentRaces.test_template
SQLite	'PostgreSQL interleaved commits'	apps.maintenance.tests.test_document_races.OuterDocumentABA.test_f5_manufacturer_recovers
SQLite	'PostgreSQL interleaved commits'	apps.maintenance.tests.test_document_races.OuterDocumentABA.test_f5_manufacturer_repeats
SQLite	'PostgreSQL interleaved commits'	apps.maintenance.tests.test_document_races.OuterDocumentABA.test_f5_manufacturer_then_submission
SQLite	'PostgreSQL interleaved commits'	apps.maintenance.tests.test_document_races.OuterDocumentABA.test_f5_model_recovers
SQLite	'PostgreSQL interleaved commits'	apps.maintenance.tests.test_document_races.OuterDocumentABA.test_f5_model_repeats
SQLite	'PostgreSQL interleaved commits'	apps.maintenance.tests.test_document_races.OuterDocumentABA.test_f5_model_then_submission
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.OuterDocumentRaces.test_decision
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.OuterDocumentRaces.test_draft
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.OuterDocumentRaces.test_exemption
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.OuterDocumentRaces.test_f5_only_manufacturer_changes
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.OuterDocumentRaces.test_f5_only_model_changes
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.OuterDocumentRaces.test_inspection_batch
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.OuterDocumentRaces.test_ledger
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.OuterDocumentRaces.test_maintenance_batch
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.OuterDocumentRaces.test_only_submission_changes
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.OuterDocumentRaces.test_review
SQLite	'PostgreSQL concurrent document reads'	apps.maintenance.tests.test_document_races.OuterDocumentRaces.test_template
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_exemption_races.RaceTests.test_account_deleted_before_lock
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_exemption_races.RaceTests.test_approval_after_record
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_exemption_races.RaceTests.test_approval_race
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_exemption_races.RaceTests.test_correct_withdraw
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_exemption_races.RaceTests.test_draft_after_record
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_exemption_races.RaceTests.test_draft_race
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_exemption_races.RaceTests.test_first_save
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_exemption_races.RaceTests.test_maintenance_after_record
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_exemption_races.RaceTests.test_maintenance_race
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_exemption_races.RaceTests.test_operator_after_record
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_exemption_races.RaceTests.test_operator_race
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_inspection_races.InspectionRaceTests.test_different_roles
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_inspection_races.InspectionRaceTests.test_draft_first
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_inspection_races.InspectionRaceTests.test_enclosing_transaction
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_inspection_races.InspectionRaceTests.test_replacement_first
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_inspection_races.InspectionRaceTests.test_same_number
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_inspection_races.InspectionRaceTests.test_snapshot
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_inspection_races.InspectionRaceTests.test_stale_writer
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_business_approval
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_change_code
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_configuration
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_exemption
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_first_draft
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_inspection
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_manual_transaction
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_new_code
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_replacement
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_resubmission
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_review
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.SnapshotTests.test_business_approval
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.SnapshotTests.test_change_code
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.SnapshotTests.test_configuration
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.SnapshotTests.test_exemption
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.SnapshotTests.test_first_draft
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.SnapshotTests.test_inspection
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.SnapshotTests.test_new_code
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.SnapshotTests.test_replacement
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.SnapshotTests.test_resubmission
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_legacy_races.SnapshotTests.test_review
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_readiness_races.ConcurrentReadTests.test_configuration
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_readiness_races.ConcurrentReadTests.test_exemption
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_readiness_races.ConcurrentReadTests.test_manual_transaction_keeps_ownership
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_readiness_races.ConcurrentReadTests.test_new_selection_during_first_read
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_readiness_races.ConcurrentReadTests.test_outer_read_committed_retries
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_readiness_races.ConcurrentReadTests.test_repeatable_read
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_readiness_races.ConcurrentReadTests.test_replacement
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_readiness_races.ConcurrentReadTests.test_review
SQLite	'PostgreSQL concurrent roster preflight'	apps.maintenance.tests.test_roster_races.ManualRosterRaces.test_configuration
SQLite	'PostgreSQL concurrent roster preflight'	apps.maintenance.tests.test_roster_races.ManualRosterRaces.test_draft
SQLite	'PostgreSQL concurrent roster preflight'	apps.maintenance.tests.test_roster_races.ManualRosterRaces.test_submission
SQLite	'PostgreSQL concurrent roster preflight'	apps.maintenance.tests.test_roster_races.ManualRosterRaces.test_template
SQLite	'PostgreSQL concurrent roster preflight'	apps.maintenance.tests.test_roster_races.OuterRosterRaces.test_configuration
SQLite	'PostgreSQL concurrent roster preflight'	apps.maintenance.tests.test_roster_races.OuterRosterRaces.test_draft
SQLite	'PostgreSQL concurrent roster preflight'	apps.maintenance.tests.test_roster_races.OuterRosterRaces.test_submission
SQLite	'PostgreSQL concurrent roster preflight'	apps.maintenance.tests.test_roster_races.OuterRosterRaces.test_template
SQLite	'PostgreSQL concurrent roster preflight'	apps.maintenance.tests.test_roster_races.RosterRaces.test_configuration
SQLite	'PostgreSQL concurrent roster preflight'	apps.maintenance.tests.test_roster_races.RosterRaces.test_draft
SQLite	'PostgreSQL concurrent roster preflight'	apps.maintenance.tests.test_roster_races.RosterRaces.test_submission
SQLite	'PostgreSQL concurrent roster preflight'	apps.maintenance.tests.test_roster_races.RosterRaces.test_template
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_simulation_read_races.OuterReadRaces.test_decision
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_simulation_read_races.OuterReadRaces.test_new_selection
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_simulation_read_races.OuterReadRaces.test_removed_template
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_simulation_read_races.OuterReadRaces.test_rename
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_simulation_read_races.OuterReadRaces.test_submit
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_simulation_read_races.ReadRaces.test_decision
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_simulation_read_races.ReadRaces.test_new_selection
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_simulation_read_races.ReadRaces.test_removed_template
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_simulation_read_races.ReadRaces.test_rename
SQLite	'PostgreSQL concurrent commits'	apps.maintenance.tests.test_simulation_read_races.ReadRaces.test_submit
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.DecisionRaces.test_checked_first
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.DecisionRaces.test_decision_race
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.DecisionRaces.test_disable_after_checked
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.DecisionRaces.test_disable_after_return
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.DecisionRaces.test_disable_before_checked
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.DecisionRaces.test_disable_before_return
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.DecisionRaces.test_replace_first
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_disable_after
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_disable_first
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_editor_waits_draft
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_editor_waits_exemption
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_editor_waits_inspection
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_editor_waits_maintenance
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_editor_waits_review
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_replace_after
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_replace_first
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_submit_waits_draft
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_submit_waits_exemption
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_submit_waits_inspection
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_submit_waits_maintenance
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_submit_waits_review
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_two_submitters
SQLite	'PostgreSQL concurrency'	apps.maintenance.tests.test_template_review_races.TemplateReviewRaces.test_approve_vs_reject
SQLite	'PostgreSQL concurrency'	apps.maintenance.tests.test_template_review_races.TemplateReviewRaces.test_duplicate_approval
SQLite	'PostgreSQL concurrency'	apps.maintenance.tests.test_template_review_races.TemplateReviewRaces.test_submit_vs_edit
SQLite	'PostgreSQL concurrency'	apps.maintenance.tests.test_template_version_races.TemplateRevisionRaces.test_different_content
SQLite	'PostgreSQL concurrency'	apps.maintenance.tests.test_template_version_races.TemplateRevisionRaces.test_same_content
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_disable_actor_race
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_disable_after_save
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_disjoint_items_share_counter
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_new_draft_after_save
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_new_draft_race
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_read_during_commit
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_review_after_save
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_review_race
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_template_approval_after_save
SQLite	'PostgreSQL row locks'	apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_template_approval_race
PostgreSQL	'SQLite vendor guard coverage'	apps.assets.tests.test_controlled_asset_import_apply.ControlledAssetImportGateTests.test_apply_rejects_sqlite_without_bypassing_vendor_guard
```

</details>
