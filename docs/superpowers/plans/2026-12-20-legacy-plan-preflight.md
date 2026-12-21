# Task 12 第十四阶段旧计划逐设备只读迁移预检 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让工程师按原文件、工作表和行号，逐设备找出旧计划相对指定已审目录及最新设备稿的漏项、冲突和缺失依据。

**Architecture:** 先固定人工整理的旧行，批量定位设备、核实指定目录。将每台设备的可信整稿读一次，纯函数对照身份、状态及明确参数，最后按原行生成不可变报告。整批共享读取视图，已有 PostgreSQL 事务内核对前后与中间证据。

**Tech Stack:** 现有 Python 3.12、Django 5.2、PostgreSQL 16 和内存 SQLite。沿用项目依赖。

**Spec:** [已批准设计 L01–L14](../specs/2026-12-20-legacy-plan-preflight-design.md)，2026-12-20 批准稿 `5349cbd`，合并基线 `main@6e52cb1`。用户已确认在当前会话逐项 TDD、独立提交及整分支审查。

## Global Constraints

- 单次调用显式指定一个已审目录。只看旧行对应的最新稿，禁止回退旧轮或上稿。设备和任务号保留前导零，仅 `strip().casefold()`。中文描述只去首尾空白。
- 保留每一行及周期原文。旧号、未知号和冲突待人工核对。同名候选不能自动认定。重复无胜出者。描述或职责冲突停在目录，只有分组改变可继续对照。
- 仅比较人工明确整理的规则和参数。缺失、非法、无法核实、外部待核分列。点检不允许 `runtime` 或 `dual`。不计算实际到期日。
- 只交付内部只读查询。无新表、迁移、业务写入、行锁、真实数据、Excel 解析、外部调用、页面、公开 API、审批、生效和派单。只用合成测试数据。
- 在 `codex/task12-phase-fourteen` 逐项红灯、绿灯、整理、独立提交。保留原工作区和前期分支。远端发布另行授权。

## Review Focus

- F1 重复坐标的冲突直到第三行才出现。前两行也须撤销归属，不能留下设备稿信息（任务 2）。
- F2 同号描述变化且另一编号恰好同名。禁止改用候选，也不能因同设备另有正常行而暴露该稿内行（任务 3、7）。
- F3 Monthly 被校验器补为纯日历。对照双触发时不能据此判规则变化，显式纯日历才算差异（任务 4）。
- F4 同组两份不完整记录互补，第三份只有明确零基准。不得合并资料、吞掉零或捏造冲突（任务 5）。
- F5 外层事务中原本未命中的设备号被登记，或中间结果过期而前后坐标相同。整个批次须重查，包括无稿和诊断结果（任务 8）。

---

## 文件、数据与运行约定

相对 `apps/maintenance/` 新建 `legacy_rows.py`、`legacy_assets.py`、`legacy_catalog.py`、`legacy_rules.py`、`legacy_duplicates.py`、`legacy_drafts.py`、`legacy_preflight.py`、`legacy_consistency.py`，分别处理原行、设备、目录、参数、重复、稿件、报告、一致读取。各项的测试使用同名文件加 `tests/test_` 前缀。只在第 8 项接通正式入口，调用方从 `apps.maintenance.legacy_preflight` 导入 `LegacyPlanRow`、`LegacyPlanReport`、`preflight_legacy_plans`。沿用现有整稿、目录和规则接口，不更改既有语义。

在独立工作树根目录运行。下例适用于当前主机，每个新终端先设置这些变量和函数。基线 SQLite 883 项中 812 通过、71 跳过。PostgreSQL 882 通过、1 跳过。

```sh
export PY=/Users/louiswang/Maintenance/TPM/.venv/bin/python DEBUG=true PYTHONDONTWRITEBYTECODE=1
export MT=apps.maintenance.tests
run_legacy_tests() { "$PY" manage.py test --settings=config.test_settings "$@"; }
git status --short --branch
./scripts/codex-check
run_legacy_tests
```

每项第 1 步的代码给出测试名和关键断言，变量由该步指定的样例与接口产生。`SimpleTestCase` 用于无数据库的规则，数据库用 `TestCase`。沿用 `tests.inspection_fixtures.InspectionFixture` 的设备 A、`catalog_a`、第 1 稿周维护 `Straße/紧固` 与日点检 `001/读数`。`expanded()` 另选月维护 `M-1/润滑` 和 Other 维护 `M02/检查`。`TIME`、`FIRST` 来自 `tests.test_trigger_rules`。仅准备已登记目录的测试夹具可在内存生成合成目录。预检本身不读工作簿。

红灯必须对应所列缺失接口或行为，环境错误先修正。绿灯后整理并重跑同一命令。每项提交时 `files` 仅列本项实际改动的仓库相对路径，`message` 用本项末步给出的说明。每步验证后勾选，随该项一并提交本计划的进度。

```sh
git add -- "${files[@]}" && git diff --cached --check && git commit -m "$message" -- "${files[@]}"
```

### Task 1: 固定原行、定位字段错误和来源重复（L01、L12）

**Files** 新建 `legacy_rows.py`、`tests/test_legacy_rows.py`。

**Interfaces** 输入 `LegacyPlanRow` 采用设计第 2 节的字段顺序 `source_ref, sheet, row_number, asset_code, asset_id, former_code, task_id, description_cn, responsible, cadence, period_text, parameters, reference`，按关键字传入，`former_code=False`，其余缺省 `None`。导出 `prepare_rows(catalog_id: UUID, rows: tuple[LegacyPlanRow, ...]) -> tuple[PreparedRow, ...]`、`Issue(code, path, advice, related=())`。`PreparedRow` 包含 `position, raw, location, asset_key, task_key, description, responsible, cadence, values, issues`。`raw` 为安全标量快照，`location` 为有效来源三元组或 `None`，`values` 为不可变参数键值对，`issues` 为元组。

- [x] 1. 测空批、非 UUID、非元组、第二位为非行对象。另传 `" A "`、`" STRASSE "`、`"001"`、数值 1、NUL、空描述、布尔行号和未知对象。两行同坐标，首行参数在返回后修改。输入期望保留 `" 每季度 "` 和文件引用原样。

```python
def test_call_error(self): self.assertEqual((exc.code, exc.params["position"]), ("invalid_preflight", 2))
def test_position(self): self.assertEqual((r.position, r.asset_key, r.task_key), (1, "a", "strasse"))
def test_bad_coordinate(self): self.assertEqual((bad.location, bad.issues[0].path), (None, "row_number"))
def test_original(self): self.assertEqual((r.raw.period_text, dict(r.values)["frequency"]), (" 每季度 ", "quarterly"))
def test_repeated_location(self): self.assertEqual(duplicate.related, (1, 2))
```

- [x] 2. 运行 `run_legacy_tests "$MT.test_legacy_rows"`，预期缺少 `prepare_rows`。
- [x] 3. 实现以上接口。调用错误抛 `ValidationError(code="invalid_preflight")`，只有单行对象类型错误才带批内序号。行内资料错误累计到该行。用 `normalize_asset_code`、`task_key` 和现有两种枚举，规范化前先查类型。冻结嵌套值，未知对象只诊断，不求值或转字符串。对完整坐标建位置索引，标 `source_duplicate`。
- [x] 4. 重跑第 2 步，全部通过，准备阶段零 SQL。
- [x] 5. 提交 `Preserve each prepared legacy row and its source diagnostics`。

### Task 2: 按当前设备号划分设备和未归属行（L02、L06、F1）

**Files** 新建 `legacy_assets.py`、`tests/test_legacy_assets.py`。

**Interfaces** 消费 `PreparedRow`。导出 `resolve_assets(rows: tuple[PreparedRow, ...]) -> tuple[Ownership, ...]`，每个 `Ownership(row, asset, issues)` 保持输入次序，`asset` 取现有 `asset_plan_selection.AssetRef | None`。

- [x] 1. 建 A、B、001、1。覆盖大小写、数字误传、旧号复用、未知号、非法或互相矛盾的 UUID、非法旧号标记、存储键损坏。给同坐标的 A、A、B 及同设备不同任务。额外测命中号与外部旧 UUID 不符时不会附带设备名称或稿号。再以相同设备号、不同行号比较 1 行与 40 行的查询数。

```python
def test_distinct_codes(self): self.assertEqual([x.asset.asset_code for x in hits], ["001", "1"])
def test_guards(self): self.assertTrue(all(x.asset is None for x in blocked))
def test_late_conflict(self): self.assertEqual([x.asset for x in same_location], [None] * 3)
def test_lookup_once(self): self.assertEqual(q40, q1)
```

- [x] 2. 运行 `run_legacy_tests "$MT.test_legacy_assets"`，预期缺少 `resolve_assets`。
- [x] 3. 按去重后的 `asset_code_key__in` 批量查 `Asset`，校验显示号与存储键，UUID 只作交叉核验。区分 `asset_missing, asset_unknown, asset_former, asset_conflict, asset_inconsistent` 和仅按当前号的 `current_code_only`。整组检查同坐标上相互矛盾的明确设备或任务编号及 UUID，先标 `source_conflict` 再确定最终归属。不得按名称、旧号、UUID 猜设备。
- [x] 4. 运行 `run_legacy_tests "$MT.test_legacy_assets" "$MT.test_legacy_rows"`，全部通过。
- [x] 5. 提交 `Resolve current asset codes and isolate conflicting source rows`。

### Task 3: 核实指定目录、候选及允许对照的范围（L03–L05、F2）

**Files** 新建 `legacy_catalog.py`、`tests/test_legacy_catalog.py`。

**Interfaces** 导出 `load_catalog(catalog_id: UUID) -> CatalogIndex` 和 `match_task(row: PreparedRow, catalog: CatalogIndex) -> TaskMatch`。内部 `CatalogIndex` 存 `catalog_id, approved, problem, by_key, by_description`，`approved` 为 `ApprovedCatalog | None`。返回 `TaskMatch(target, candidates, allow_draft, allow_period, issues)`，目标与候选均用现有 `catalog_comparison.SourceItem`，候选为元组，目标可空。

- [x] 1. 在 `tests.test_template_versions.TemplateFixture` 上测不存在、待审、驳回、缺业务决定、未解决争议、快照损坏和正常批准。用额外合成目录的同一张表中按行排列的 001、002 两条“读数”测排序。覆盖缺号、非法号、未知号、零或单一候选、标点微差。用例之间隔离目录批准历史，避免无意触发跨目录编号争议。同号 `Straße` 的描述填“读数”，另测仅改职责、仅改分组、缺描述、缺分组。

```python
def test_unavailable(self): self.assertEqual((match.target, match.candidates, match.allow_draft), (None, (), False))
def test_single_candidate(self): self.assertEqual((match.target, match.candidates[0].item.task_id), (None, "001"))
def test_two_candidates(self): self.assertEqual([x.item.task_id for x in match.candidates], ["001", "002"])
def test_same_name_elsewhere(self): self.assertEqual((match.target.item.task_id, match.candidates, match.allow_draft), ("Straße", (), False))
def test_changed_group(self): self.assertEqual((match.allow_draft, match.allow_period, match.issues[0].code), (True, True, "cadence_changed"))
def test_no_group(self): self.assertEqual((match.allow_draft, match.allow_period), (True, False))
```

- [x] 2. 运行 `run_legacy_tests "$MT.test_legacy_catalog"`，预期缺少 `load_catalog`。
- [x] 3. 用 `load_snapshots({catalog_id})`、`approved_evidence(catalog_id)` 校验身份、最新轮次及双决定。将已知失败分别映射为 `catalog_not_found, catalog_unapproved, catalog_inconsistent`，禁用整个索引。按 `SHEET_ORDER` 和源行号建中文描述索引。编号命中优先，按设计 3.2 决定两个开关。候选、描述冲突、职责冲突或未知职责均关闭两者。分组不同保留提示。目录事实与前一步设备定位独立。
- [x] 4. 运行 `run_legacy_tests "$MT.test_legacy_catalog" "$MT.test_catalog_comparison" "$MT.test_catalog_reviews"`，全部通过。
- [x] 5. 提交 `Verify the named catalog and keep description candidates unbound`。

### Task 4: 比较明确的周期字段并保留缺口（L09–L12、F3）

**Files** 新建 `legacy_rules.py`、`tests/test_legacy_rules.py`。

**Interfaces** `assess_legacy(row: PreparedRow) -> LegacyParameters` 输出 `values, explicit, missing, issues, comparable`。`explicit` 为有明确依据的字段名集合，`values` 为规范化键值对。`compare_parameters(left: LegacyParameters, right: LegacyParameters) -> tuple[Difference, ...]` 产出 `Difference(field, before, after)`。`draft_parameters(row: ReadinessRow) -> LegacyParameters` 只适配本稿已核实值。缺口留在各自一侧，差异只含可比的双边值。

- [x] 1. 用 `TIME`、`FIRST` 构造表驱动测试。Other 季度仅给 `rule, frequency`，对照完整月度。固定日、周、月逐一测。Monthly 隐含与显式纯日历均对照同频双触发。覆盖每班、条件、厂家文件换版与三种下层规则、仅有厂家原文、缺分支、错误职责、点检误填两种运行量规则。两边首次时点、日历引用、依据同时改变时逐字段保留差异。测零基准、小时与次数、单位缺失、非法阈值、未知字段和 `America/New_York` 的 2026-11-01 01:30 两个偏移及 03-08 02:30 跳时。

```python
def test_quarter(self): self.assertEqual((fields, old.missing), (("frequency",), ("first_due", "basis", "calendar")))
def test_text_only(self): self.assertEqual((old.values, old.missing), ((), ("rule",)))
def test_unspecified_runtime(self): self.assertEqual((implicit_fields, explicit_fields), ((), ("rule",)))
def test_units(self): self.assertEqual(fields, ("unit",))
def test_zero(self): self.assertEqual(dict(old.values)["baseline"], Decimal("0"))
def test_multiple_fields(self): self.assertEqual(fields, ("basis", "calendar", "first_due"))
def test_ambiguous_clock(self): self.assertEqual((fold_fields, gap.comparable), (("first_due",), False))
def test_invalid_operator(self): self.assertEqual((old.comparable, old.issues[0].path), (False, "parameters.rule"))
```

- [x] 2. 运行 `run_legacy_tests "$MT.test_legacy_rules"`，预期缺少 `assess_legacy`。
- [x] 3. 记录人工字段后再调用 `trigger_rules.assess` 或 `inspection_rules.assess_inspection`。分组本身可证明固定频次。维护固定组未提供规则时保留日历字段，列 `rule` 待补并提示运行量未知。点检不要求补运行量。未选择 Other 规则或厂家下层时，分别标 `rule` 或 `underlying` 待补，保留旧原值，不用新稿反填。非法值取出领域错误路径，暂停该行周期比较。保留有效输入与仍可确定的缺口。
- [x] 4. 按字段名稳定输出差异。只比较有证据的相同分支及共有日历或运行量字段，单位未明或不同不比读数。厂家先比文件与下层类别，下层相同再比其参数。数值用精确十进制。时间用 `trigger_rules.encode(..., compare=True)` 的本地时刻、偏移与时区键核对，在结果中保持不可变。重确认不参与比较。
- [x] 5. 运行 `run_legacy_tests "$MT.test_legacy_rules" "$MT.test_trigger_rules" "$MT.test_inspection_rules"`，全部通过。
- [x] 6. 提交 `Compare only evidenced legacy rule fields and preserve unknowns`。

### Task 5: 定位跨文件重复与冲突，不合并原行（L06、L11、F4）

**Files** 新建 `legacy_duplicates.py`、`tests/test_legacy_duplicates.py`。

**Interfaces** `find_duplicates(owners: tuple[Ownership, ...], parameters: dict[int, LegacyParameters]) -> tuple[DuplicateGroup, ...]`。以批内位置查参数。`DuplicateGroup(asset_id, task_key, positions, conflicts)` 的 `conflicts` 为含字段路径和相关位置的 `Issue` 元组。

- [x] 1. 用三份文件记录同台设备同一 Other 维护任务，都明确 `rule="runtime"`，第一行给小时阈值，第二行给采样时间，第三行给 `unit="hours"` 和 `baseline=0`。完全相同两行和不同依据另设用例。再让第 4 行给出同单位的基准 5。另测未知同号、空号、同名候选、不同设备、未归属、相同参数不同原文，输入顺序打散。

```python
def test_identical(self): self.assertEqual((g.positions, g.conflicts), ((1, 3), ()))
def test_complementary(self): self.assertEqual((g.positions, g.conflicts, dict(params[3].values)["baseline"]), ((1, 2, 3), (), 0))
def test_contradiction(self): self.assertEqual((issue.path, issue.related), ("parameters.baseline", (3, 4)))
def test_wording(self): self.assertEqual([i.path for i in g.conflicts], ["period_text"])
def test_unmatched(self): self.assertEqual([g.task_key for g in groups], ["unknown"])
```

- [x] 2. 运行 `run_legacy_tests "$MT.test_legacy_duplicates"`，预期缺少 `find_duplicates`。
- [x] 3. 按稳定 UUID 和非空合法任务键建组，不依赖目录批准或候选。多行即保留全组位置，按首次出现排序。逐字段收集明确的不同值及对应位置。原文、描述、职责、分组与 `reference` 分开核对。参数复用任务 4 的可比规则，冲突不扩散到缺值行。既不填另一行的缺口，也不选出代表行。
- [x] 4. 运行 `run_legacy_tests "$MT.test_legacy_duplicates" "$MT.test_legacy_rules"`，全部通过。
- [x] 5. 提交 `Flag duplicate legacy tasks without choosing a winning record`。

### Task 6: 辨别最新稿中的漏选、排除、判断和资料状态（L05、L07–L12）

**Files** 新建 `legacy_drafts.py`、`tests/test_legacy_drafts.py`。

**Interfaces** `index_draft(catalog: ApprovedCatalog, report: ReadinessReport) -> DraftIndex`，内部按目录明细 ID 检索。`compare_draft(index: DraftIndex, task: TaskMatch, old: LegacyParameters) -> DraftLine | None`。冻结结果 `DraftLine` 提供 `state, plan_item_id, position, origin_number, config_state, last_number, values, missing, differences, external, issues`，保留可信的行级事实，不回传整份 `ReadinessReport`。

- [x] 1. 用 `read_plan_readiness` 取得真实合成稿。依次测试无稿 B、A 未选 M02、已选待判断、明确排除并记录豁免、点检单独适用、`expanded()` 后配置 M02 月度、重判、换版。用 `dataclasses.replace` 隔离验证跨目录、轮次矛盾和行来源错误。参照 `test_inspection_readiness` 构造共同与单侧损坏，验证不回退、不泄露。新稿里只有的项目不生成旧行。

```python
def test_draft_states(self): self.assertEqual(states, ["尚未建稿", "本稿未勾选", "待判断", "已排除", "适用"])
def test_lineage(self): self.assertEqual(states, ["目录版本待核", "本稿无法核实", "本稿须重选"])
def test_exempt(self): self.assertIn("exemption_conflict", [i.code for i in maintenance.issues])
def test_operator(self): self.assertNotIn("exemption_conflict", [i.code for i in inspection.issues])
def test_quarter_to_month(self): self.assertEqual(line.differences, (Difference("frequency", "quarterly", "monthly"),))
def test_reconfirm(self): self.assertEqual((line.config_state, line.differences), ("reconfirm_required", ()))
def test_damage(self): self.assertEqual((bad.values, bad.differences, healthy.config_state), ((), (), "filled"))
```

- [x] 2. 运行 `run_legacy_tests "$MT.test_legacy_drafts"`，预期缺少 `index_draft`。
- [x] 3. 先检查 `draft_required`、共同损坏、目录 UUID 和轮次、正式替代及适用的单侧问题。交叉核验 `row.item.source.source` 的目录身份、明细 ID 与任务键，来源不一致不能报漏选。只比较已选行，不引入模板比对项。版本不符、换版、坏证据按设计第 4 节返回相应状态，优先保护受损字段。
- [x] 4. 对 `allow_draft=False` 返回 `None`。关联可信项时用 `item.status`、`item.origin`、`last_number` 和 `empty, partial, reconfirm_required, filled` 区分状态。仅可比较的适用项调用任务 4。分列本稿缺口、外部类别和旧缺口。只有当前有效的 `recorded` 豁免触发旧维护记录提示，不用过期历史或受损豁免。
- [x] 5. 运行 `run_legacy_tests "$MT.test_legacy_drafts" "$MT.test_asset_plan_readiness" "$MT.test_inspection_readiness" "$MT.test_readiness_integrity"`，全部通过。
- [x] 6. 提交 `Distinguish legacy omissions from exclusions and unverifiable draft evidence`。

### Task 7: 汇总逐设备报告并证明查询只读（L01–L08、L11–L13、F2）

**Files** 新建 `legacy_preflight.py`、`tests/test_legacy_preflight.py`。

**Interfaces** `read_batch(catalog_id: UUID, rows: tuple[PreparedRow, ...]) -> BatchRead` 仅供一致性边界内部使用。`BatchRead(report, owners, catalog, drafts)` 保留核对所需的中间对象，`drafts` 为 UUID 到 `ReadinessReport` 的映射。对外只交付冻结的 `LegacyPlanReport(catalog_id, approved, catalog_problem, groups, unassigned, duplicates, counts, external, issues)`。`AssetGroup(asset, header, rows)` 的 `header` 给出整稿结论、目录及模板版次、稿号、复核号、两配置号和豁免号。`LegacyLine(row, task, old, draft, related, issues, outcome)` 按位置保留原始信息。`counts` 包含 `total, outcomes, risks, duplicate_groups`。

- [x] 1. 构造 A、B、A、旧号、A 五行。第 1、5 行是已填 `TIME` 的同一周维护，第 3 行同号但描述冲突。B 无稿。再单独构造四类主要结果各一行、非法行与合法行并存、坏目录、全候选、空配置及双方完整一致（维护侧旧行显式 `rule="calendar"`）。检查 `related`、问题路径、外部待核与总数。修改原输入，遍历结果须零 SQL。

```python
def test_partition(self): self.assertEqual([[x.row.position for x in g.rows] for g in r.groups], [[1, 3, 5], [2]])
def test_conflict_hidden(self): self.assertIsNone(r.groups[0].rows[1].draft)
def test_reconcile(self): self.assertEqual((sum(dict(r.counts.outcomes).values()), r.counts.total), (5, 5))
def test_external(self): self.assertEqual(r.external, ((self.asset.pk, self.m, "calendar"),))
def test_one_of_each(self): self.assertEqual([dict(r.counts.outcomes)[k] for k in labels], [1, 1, 1, 1])
def test_read_only(self): self.assertEqual((after, writes, locks, q40), (before, [], [], q1))
def test_unknown_error(self): self.assertRaises(DatabaseError, read_batch, self.catalog_a.pk, prepared)
```

- [x] 2. 用 `CaptureQueriesContext` 比同一已配置设备的 1 与 40 条源行，保持同一目标与非空分支。核对无写 SQL、无行锁，预检前后台账、目录、草稿、计数器、历史和工单不变。禁止工作簿读取与外部调用，注入数据库及未知程序错误均向上抛出。
- [x] 3. 运行 `run_legacy_tests "$MT.test_legacy_preflight"`，预期缺少 `read_batch`。
- [x] 4. 按任务 1–5 的接口组合。只有可信设备且存在可关联任务才调用 `asset_plan_readiness._read_once(asset_id)`，每台每次尝试一次。将任务 6 的结果投影到原行。无稿时稿号按设计约定显示 0，不适用和不可核实的编号留空。无可关联项时 `header=None`。跨版本时并列可信标识。
- [x] 5. 按设计第 6 节依次归入“来源无法核实”“需人工核对”“仍需补录”“本次可比字段一致”。输出按位置、问题类别去重的风险数与重复组数。保留独立提示，按 `(asset_id, plan_item_id, category)` 去重外部待核。不得新增允许迁移或执行的标志。
- [x] 6. 运行 `run_legacy_tests "$MT.test_legacy_preflight" "$MT.test_legacy_drafts" "$MT.test_legacy_duplicates"`，全部通过。
- [x] 7. 提交 `Report every legacy row with reconciled per-asset counts and bounded reads`。

### Task 8: 提供整批一致的只读入口并完成双库验收（L13、L14、F5）

**Files** 新建 `legacy_consistency.py`、`tests/test_legacy_consistency.py`、`tests/test_legacy_races.py`，修改 `legacy_preflight.py`、`tests/test_legacy_preflight.py`。验收后更新根目录 `STATUS.md`、本计划与 [Task 12 待办](2026-11-30-equipment-maintenance-backlog.md)。

**Interfaces** `legacy_preflight.preflight_legacy_plans(*, catalog_id: UUID, rows: tuple[LegacyPlanRow, ...]) -> LegacyPlanReport` 从 `legacy_rows` 重新导出 `LegacyPlanRow`，先调用 `prepare_rows` 一次，再以 `read_batch` 为回调。`legacy_consistency.consistent_batch(catalog_id: UUID, rows: tuple[PreparedRow, ...], read: Callable[[UUID, tuple[PreparedRow, ...]], BatchRead]) -> LegacyPlanReport`。`checked_batch` 与 `consistent_batch` 同签名，负责可在两库单测的重读逻辑。`coordinates(catalog_id: UUID, rows: tuple[PreparedRow, ...]) -> BatchCoordinates` 和 `BatchCoordinates.matches(self, batch: BatchRead) -> bool` 负责外层事务。通过类型检查专用导入避免循环引用。

- [x] 1. 让任务 7 的集成断言也覆盖公开入口。在外层事务核对函数中用 `Mock` 插入未命中转命中、改号、目录状态变化、单侧诊断、同编号不同末批主键、前后相同但中间报告旧点检号。另测重复变化和输入参数在重试间被改写。

```python
def test_stale_middle(self): self.assertEqual((read.call_count, result), (2, fresh))
def test_diagnostic_retry(self): self.assertEqual((len(result.unassigned), read.call_count), (0, 2))
def test_never_stable(self): self.assertEqual((exc.code, read.call_count), ("preflight_changed", 2))
def test_connection(self): self.assertEqual((autocommit_after, isolation_after), (autocommit_before, isolation_before))
```

- [x] 2. 用 `TransactionTestCase` 和两个连接。参照 `tests.test_readiness_races.interleave` 以事件暂停指定 SELECT 后的读取，用第二连接提交设备改号、补建原未知号、目录驳回后重送或业务批准、首次建稿、复核、两类配置追加、豁免和模板正式替代。用 10 秒事件超时、20 秒线程超时，线程退出关闭连接。禁止依赖固定睡眠。独立读和外层事务分别断言整份结果，不能只检查第一台设备。涉及目录重送时另建处于驳回状态的目录，禁止给已批准目录重开轮次。若重送前后目录都不可用，外层事务用读取次数验证重试，不强求两次报告的文案不同。

```python
def test_snapshot(self): self.assertEqual((during, during == fresh), (before, False))
def test_outer_retry(self): self.assertEqual((during, during == before), (fresh, False))
def test_resubmission(self): self.assertEqual((read.call_count, during.approved), (2, None))
def test_new_code(self): self.assertEqual((len(before.unassigned), len(fresh.unassigned)), (1, 0))
```

- [x] 3. 运行 `run_legacy_tests "$MT.test_legacy_consistency" "$MT.test_legacy_preflight"`，按下节第 2、3 条启动并核对临时 PostgreSQL，运行本项第 7 步命令。两库均预期缺少公开入口或一致性核对。
- [x] 4. 独立 PostgreSQL 事务第一条业务查询前执行 `SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY`。SQLite 共用一次读事务，已有事务则复用。PostgreSQL 外层事务或手动关闭自动提交时，保留原隔离级别和事务归属，不加锁、不另行提交。
- [x] 5. 外层事务在读取前后采集请求键的命中和未命中、当前 UUID 与显示信息、指定目录内容及最新轮次和决定、各可信设备的 `readiness_consistency._coordinates`。比对前后坐标和 `BatchRead` 中间映射、目录及 `ReadCoordinates.matches`，包括无稿、豁免、配置尾批、换版和损坏诊断。设备在两次读取之间消失只按已证实的变化重试。首次变化丢弃整批，再次变化抛 `ValidationError(code="preflight_changed")`，其他数据库或未知错误原样抛出。
- [x] 6. 运行 `run_legacy_tests "$MT.test_legacy_consistency" "$MT.test_legacy_preflight" "$MT.test_readiness_consistency"`，不依赖 PostgreSQL 的测试全部通过。
- [x] 7. 在第 3 步核实的临时 PostgreSQL 上重跑 `"$PY" manage.py test "$MT.test_legacy_races" "$MT.test_legacy_consistency" "$MT.test_legacy_preflight" "$MT.test_readiness_races"`。所有 PostgreSQL 交错测试必须实际执行并通过，发现遗漏行为先保留红灯再修正。
- [x] 8. 执行下节双库全量检查，记录发现数、通过数、跳过原因和剩余风险。明确预检未导入数据、未启用设备计划。
- [x] 9. 提交 `Read legacy plan preflight from one verified batch view`。

## 最终验收与交接

1. 在工作树根目录运行 `run_legacy_tests`、`"$PY" manage.py check --settings=config.test_settings`、`"$PY" manage.py makemigrations --check --dry-run --settings=config.test_settings`。要求零失败、系统检查零问题、无迁移漂移。仅允许 PostgreSQL 专用测试跳过。
2. 用以下命令单独启动 PostgreSQL 16。只使用本次创建的临时目录和 Unix socket，任何启动或身份核对失败都先停下排查。不得改连默认主机。

```sh
export PG_BIN=/opt/homebrew/opt/postgresql@16/bin
export DB_HOST="$(mktemp -d /private/tmp/tpm-p14-db.XXXXXXXX)"
export DB_PORT=55594 DB_USER="$(id -un)" DB_NAME=tpm_p14 DB_PASSWORD="" ALLOWED_HOSTS=testserver,example.test
"$PG_BIN/initdb" -D "$DB_HOST/data" -U "$DB_USER" -A trust -E UTF8 --locale=C
"$PG_BIN/pg_ctl" -D "$DB_HOST/data" -l "$DB_HOST/server.log" -o "-h '' -k $DB_HOST -p $DB_PORT" -w start
```

3. 单独核对实例。仅当数据库为 `tpm_p14`、用户为 `$DB_USER`、数据目录为 `$DB_HOST/data`、服务器地址为空且测试进程继承上述连接变量时继续。

```sh
"$PG_BIN/createdb" -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" "$DB_NAME"
"$PG_BIN/psql" -X -v ON_ERROR_STOP=1 -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -c "SELECT current_database(), current_user, current_setting('data_directory'), inet_server_addr()"
```

4. 运行任务 8 第 7 步、`"$PY" manage.py check`、`"$PY" manage.py makemigrations --check --dry-run`、`"$PY" manage.py test`。要求两库发现总数一致、零失败、零系统问题、无迁移漂移，PostgreSQL 只允许 SQLite 专用测试跳过。
5. 不论测试成败，单独运行 `"$PG_BIN/pg_ctl" -D "$DB_HOST/data" -m fast -w stop`，用 `test ! -f "$DB_HOST/data/postmaster.pid" && test ! -S "$DB_HOST/.s.PGSQL.$DB_PORT"` 确认已退出。
6. 提交前运行 `./scripts/codex-check` 和 `git diff --check`。提交后运行 `git diff --check 6e52cb1 HEAD`、`git status --short --branch`。独立审查完整分支和 L01–L14、F1–F5，发现问题先补失败测试，逐项修复并重跑受影响检查和双库全量。报告提交、验收证据与未解决事项。保留分支，等待另行授权发布。

## 独立审查与回归

2026-12-20（纽约）按 L01–L14 和 F1–F5 审查 `6e52cb1..0c26659` 全部分支。无严重问题。以下四项重要问题各自先复现失败，再修复、回归并独立提交。

| 提交 | 覆盖情况 |
| --- | --- |
| `5c70e42` | F1 同坐标前两行只写当前号，末行写相反 UUID 时，三行全部撤销归属，不读设备稿 |
| `f65ef56` | L09、L10 未选规则仍检查启动次数整数约束，缺分组仍报告点检误用运行量及非法参数 |
| `740e663` | L14 手动关闭自动提交的 SQLite 连接在同一事务内读完整批次，调用方能回滚自己的改动 |
| `f507a3e` | F5 核对中间结果的原始计数、末批标识与目录批准轮次。持续损坏保留诊断，过期诊断整批重读 |

修复后新增回归 7 项。SQLite 全量 978 项中 886 通过，92 项 PostgreSQL 专用测试跳过。隔离 PostgreSQL 16.15 全量 978 项中 977 通过，仅跳过 SQLite 后端保护用例。两库均零失败，Django 系统检查零问题，迁移检查无漂移。PostgreSQL 专项复跑 93 项全部通过。已核实临时服务停止。只用合成数据，未导入、启用、排程或发布。

保留一项低优先级优化。重复组内逐对比较参数，超大同号组的 CPU 开销随行数平方增长。后续可按可比字段和单位建索引。数据库查询次数已验证不随同一设备旧行数量增加。
