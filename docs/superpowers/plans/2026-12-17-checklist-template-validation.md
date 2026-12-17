# Task 12 目录版本、审批依据与模板引用校验 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 对单个模板草稿执行只读校验，确保引用的项目来自同一份完整有效的静态目录，且两份模拟审批凭证与该版本及轮次相符。

**Architecture:** 提供一个纯 Python 入口，按工作簿、凭证、项目引用三步校验。任一步失败都只返回该步的有序问题，成功才按模板顺序返回不可变目录项。复用既有预检，服务不具备签发批准或排程的能力。

**Tech Stack:** 现有 Python 3.12、Django 5.2 `SimpleTestCase`、`hashlib`、`io.BytesIO`、`dataclasses`、`openpyxl` 和 `defusedxml`，不新增依赖。

**Spec:** [已批准的维护模板与逐设备计划设计](../specs/2026-12-17-maintenance-template-asset-plan-design.md) 第 3.1、3.3、8、9 节。设计和方案 A 已获确认，17 步已于 2026-12-17 在本地执行完成。代码和测试已通过 [PR #14](https://github.com/hw46hz2ddd-gif/TPM/pull/14) 合入 `main@ff63eb6`。

## Global Constraints

- 对同一份不可变工作簿字节计算 SHA-256，用 `BytesIO` 和文件名调用现有 `preflight_checklist_catalog`。解析规则版本由服务端定义。
- 仅读取 `Checklist - Daily`、`Checklist - Weekly`、`Checklist - Monthly`、`Checklist - Other` 的静态预检结果。沿用既有公式模板例外。整本 `is_valid` 为真后才读取 `items`，禁止直接从 `candidates` 选取项目。
- 工程复核和业务批准必须同一轮、均通过、引用非空且都绑定上述内容标识。模拟凭证只验证数据关系，真实性和最新轮次由后续可信审批服务保证。
- Task ID 只做 `strip().casefold()` 比较。保留目录显示值、前导零、工作表、行号、中文描述、责任及频次。允许 `Operator` 和 `Maintenance` 同属一个模板。
- 只用合成 XLSX。禁止读取真实资料或 `MD_Maintenance`，禁止把 279 项数量写成程序约束。校验服务不访问数据库，开发范围不含迁移、授权、管理命令、页面、导入、调度或 MES。
- 本计划覆盖 A01、A02 的内容身份与凭证匹配、A04 的单模板内重复和跨版本引用。审批入库与历史、跨号复核、多模板冲突、逐设备配置及 A03、A05–A18 另行规划。

## Review Focus

- T1　拒绝可变缓冲区。仅更改文件名应保留版本，修改一个描述必须改变版本。重试时复用同一份字节，避免 XLSX 打包时间影响断言。
- T1　其他表仍返回合法项目时，含公式、缺表或跨表重号的整本目录仍应失败，保留原问题位置和顺序。
- T2　同摘要、不同解析版本或审批轮次不可拼接。工程凭证不能顶替业务凭证，数字 `1` 不能冒充批准。
- T3　`Straße` 与 `STRASSE` 指向同一项，`001` 与 `1` 是不同编号。不得用普通小写或数值转换代替目录键。
- T3　混入错误版本或未知编号时，首行有效也不得返回。多次调用的问题顺序和位置须一致。

---

## 文件与约定

在 TPM 仓库根目录执行。先运行 `git status --short --branch`，记录已有改动，尤其是 `apps/common/workbooks.py` 和 `STATUS.md`。仅按列出的文件提交，不清理或暂存其他工作。

| 文件 | 责任 |
| --- | --- |
| 新建 `apps/maintenance/template_validation.py` | T1 读取与诊断，T2 核对两份凭证，T3 提供唯一公开校验入口 |
| 新建 `apps/maintenance/tests/test_template_validation.py` | 三个 `SimpleTestCase` 测试类及内存夹具，保持默认禁用数据库访问 |
| 只读 [checklist_catalog.py](../../../apps/maintenance/checklist_catalog.py) 和 [workbooks.py](../../../apps/common/workbooks.py) | 复用 `ChecklistCatalogItem`、预检及 `WorkbookReadError`，保持现有调用方和解析语义 |
| 更新 [STATUS.md](../../../STATUS.md) | T3 验证后记录实际结果和余项，保留原有修改，单独核对差异 |

下文记录类型均用 `@dataclass(frozen=True)`，集合字段用元组。测试可用 `from apps.maintenance import template_validation as v` 和 `dataclasses.replace`。所有命令从仓库根目录运行，使用已有虚拟环境。每步先确认预期失败原因，再写最小实现。

### Task 1: 绑定原始文件与预检结果

**Files:**
- Create: `apps/maintenance/template_validation.py`
- Test: `apps/maintenance/tests/test_template_validation.py`

**Interfaces:**
- Consumes: `preflight_checklist_catalog(uploaded_file: BinaryIO, *, filename: str) -> ChecklistCatalogPreflight`。
- Produces: `CatalogIdentity(sha256: str, parser_version: str)`、`_CatalogSource(identity: CatalogIdentity, items: tuple[ChecklistCatalogItem, ...])`。
- Produces: `ValidationIssue(code: str, field: str, reason: str, sheet_name: str | None = None, row_number: int | None = None)`、`ValidationFailure(issues: tuple[ValidationIssue, ...])`。失败对象没有 `items`。
- Produces: `_read_catalog(data: bytes, *, filename: str) -> _CatalogSource | ValidationFailure`。内部成功值只表明预检通过。

- [x] **Step 1: 写入目录身份和整本拒绝测试**

在测试文件用 `Workbook(write_only=True)` 和 `BytesIO` 实现 `catalog_bytes(*, daily_id="001", description="清洁", omit_other=False) -> bytes`。四张指定表首行为 `("Task ID", "Task Description\nCN", "Responsible")`，第二行依次为 `(daily_id, description, "Operator")`、`("Straße", "紧固", "Maintenance")`、`("M-1", "润滑", "Maintenance")`、`("O-1", "观察", "Operator")`。`omit_other=True` 时整张 Other 表缺失。

`CatalogSourceTests` 使用以下断言。`sha256` 来自 `hashlib`。

```python
def test_identity_uses_file_bytes_and_server_rules(self):
    data = catalog_bytes()
    a = v._read_catalog(data, filename="a.xlsx")
    self.assertEqual(a.identity, v.CatalogIdentity(sha256(data).hexdigest(), "checklist-catalog-v1"))
    self.assertEqual(a, v._read_catalog(data, filename="b.xlsx"))
    b = v._read_catalog(catalog_bytes(description="复查"), filename="a.xlsx")
    self.assertNotEqual(a.identity, b.identity)
    self.assertEqual(b.items[0].description_cn, "复查")

def test_invalid_catalog_has_no_partial_items(self):
    for data in (catalog_bytes(description="=1"), catalog_bytes(omit_other=True),
                 catalog_bytes(daily_id=" STRASSE ")):
        raw = preflight_checklist_catalog(BytesIO(data), filename="a.xlsx")
        self.assertTrue(raw.items)
        result = v._read_catalog(data, filename="a.xlsx")
        self.assertIsInstance(result, v.ValidationFailure)
        self.assertFalse(hasattr(result, "items"))
        self.assertEqual([(x.code, x.sheet_name, x.row_number, x.field, x.reason) for x in result.issues],
                         [("catalog", x.sheet_name, x.row_number, x.field_name, x.reason) for x in raw.issues])

def test_read_errors_are_diagnostics(self):
    for data, name in ((b"broken", "a.xlsx"), (catalog_bytes(), "a.xlsm")):
        failure = v._read_catalog(data, filename=name)
        self.assertEqual([(x.code, x.field) for x in failure.issues], [("workbook", "file")])
        self.assertTrue(failure.issues[0].reason)

def test_mutable_input_cannot_split_digest_and_preflight(self):
    failure = v._read_catalog(bytearray(catalog_bytes()), filename="a.xlsx")
    self.assertEqual([(i.code, i.field) for i in failure.issues], [("workbook", "file")])
```

- [x] **Step 2: 验证失败**

`env DEBUG=true ./.venv/bin/python -B manage.py test apps.maintenance.tests.test_template_validation.CatalogSourceTests --settings=config.test_settings --verbosity 2`

预期新模块不存在导致导入失败。已有模块可导入时核对实际失败断言，排除夹具和环境错误。

- [x] **Step 3: 实现目录读取**

在 `apps/maintenance/template_validation.py` 定义上述类型和 `PARSER_VERSION = "checklist-catalog-v1"`，这是首个本地规则标识，改变解析语义时递增。先检查 `data` 为不可变 `bytes`，否则返回 `workbook` 问题并定位 `file`。用同一 `data` 计算 `sha256(data).hexdigest()` 和构造 `BytesIO(data)`。仅捕获 `WorkbookReadError`，保留 `reason`。无效预检按原序映射全部问题。成功返回带内容标识的完整 `items`。不接受外部摘要、预检结果或规则版本参数。

- [x] **Step 4: 验证目录读取**

`env DEBUG=true ./.venv/bin/python -B manage.py test apps.maintenance.tests.test_template_validation.CatalogSourceTests apps.maintenance.tests.test_checklist_catalog apps.common.tests.test_workbooks --settings=config.test_settings --verbosity 1`

预期新测试和既有 18 项全部通过。

- [x] **Step 5: 仅提交本任务代码和测试**

```bash
git add -- apps/maintenance/template_validation.py apps/maintenance/tests/test_template_validation.py
git commit -m "Bind checklist preflight to immutable workbook content" -- apps/maintenance/template_validation.py apps/maintenance/tests/test_template_validation.py
```

### Task 2: 核对同版本、同轮次的两份模拟凭证

**Files:**
- Modify: `apps/maintenance/template_validation.py`
- Test: `apps/maintenance/tests/test_template_validation.py`

**Interfaces:**
- Consumes: T1 的 `CatalogIdentity`、`ValidationIssue`。
- Produces: `ReviewEvidence(stage: str, identity: CatalogIdentity, round_no: int, passed: bool, reference: str)`。
- Produces: `_review_issues(identity: CatalogIdentity, *, engineering: ReviewEvidence | None, business: ReviewEvidence | None) -> tuple[ValidationIssue, ...]`。

- [x] **Step 1: 写入凭证配对测试**

测试文件增加 `reviews(key: v.CatalogIdentity, round_no: int = 1) -> tuple[v.ReviewEvidence, v.ReviewEvidence]`。按顺序生成 `("engineering", key, round_no, True, "E-1")` 和 `("business", key, round_no, True, "B-1")` 两个对象。`ReviewEvidenceTests` 在 `setUp` 中设置 `self.key = v.CatalogIdentity("a" * 64, "checklist-catalog-v1")`。定义测试辅助方法 `self.fields(e, b)`，返回 `[i.field for i in v._review_issues(self.key, engineering=e, business=b)]`。

```python
def test_two_matching_decisions_and_resubmission(self):
    for n in (1, 2):
        e, b = reviews(self.key, n)
        self.assertEqual(v._review_issues(self.key, engineering=e, business=b), ())
    self.assertEqual(self.fields(None, None), ["engineering", "business"])
    self.assertEqual(self.fields(e, None), ["business"])
    self.assertEqual(self.fields(None, b), ["engineering"])
    self.assertEqual(self.fields(replace(e, passed=False), replace(b, reference="")),
                     ["engineering.passed", "business.reference"])
    self.assertEqual(self.fields(e, e), ["business.stage"])
    self.assertEqual(self.fields(b, e), ["engineering.stage", "business.stage"])
    self.assertEqual(self.fields(e, replace(b, round_no=1)), ["review.round_no"])

def test_rejects_each_invalid_decision_on_either_side(self):
    e, b = reviews(self.key)
    for field, bad in (("passed", False), ("passed", 1), ("reference", " \t"),
                       ("round_no", 0), ("round_no", True),
                       ("identity", replace(self.key, sha256="b" * 64)),
                       ("identity", replace(self.key, parser_version="old"))):
        self.assertEqual(self.fields(replace(e, **{field: bad}), b), [f"engineering.{field}"])
        self.assertEqual(self.fields(e, replace(b, **{field: bad})), [f"business.{field}"])
```

- [x] **Step 2: 验证失败**

`env DEBUG=true ./.venv/bin/python -B manage.py test apps.maintenance.tests.test_template_validation.ReviewEvidenceTests --settings=config.test_settings --verbosity 2`

预期缺少 `ReviewEvidence` 或 `_review_issues`，排除测试辅助函数错误。

- [x] **Step 3: 实现凭证核对**

在 `apps/maintenance/template_validation.py` 实现上述接口。先检查工程复核，再检查业务批准。缺少凭证时只报告相应角色。存在时依次检查 `stage` 与预期角色相同、`identity` 完全相同、`type(round_no) is int` 且大于零、`passed is True`、`reference` 为去空白后非空字符串。两个有效轮次不一致时最后报告 `review.round_no`。问题统一用 `code="review"`，`field` 如断言，`reason` 给出具体中文原因。返回空元组仅代表凭证关系一致。

- [x] **Step 4: 验证凭证核对及 T1 回归**

`env DEBUG=true ./.venv/bin/python -B manage.py test apps.maintenance.tests.test_template_validation --settings=config.test_settings --verbosity 1`

预期两个测试类全部通过，无数据库访问。

- [x] **Step 5: 仅提交本任务代码和测试**

```bash
git add -- apps/maintenance/template_validation.py apps/maintenance/tests/test_template_validation.py
git commit -m "Check paired review evidence against one catalog identity and round" -- apps/maintenance/template_validation.py apps/maintenance/tests/test_template_validation.py
```

### Task 3: 校验模板草稿并返回完整结果

**Files:**
- Modify: `apps/maintenance/template_validation.py`, `STATUS.md`
- Test: `apps/maintenance/tests/test_template_validation.py`

**Interfaces:**
- Consumes: T1 的 `_read_catalog`、`CatalogIdentity`、`ValidationFailure`、`ValidationIssue`，T2 的 `ReviewEvidence`、`_review_issues`。
- Produces: `TemplateReference(identity: CatalogIdentity, task_id: str)`、`TemplateSelection(identity: CatalogIdentity, items: tuple[ChecklistCatalogItem, ...])`。
- Produces: `validate_template(data: bytes, *, filename: str, engineering: ReviewEvidence | None, business: ReviewEvidence | None, references: tuple[TemplateReference, ...]) -> TemplateSelection | ValidationFailure`。对外只提供这一个校验入口，调用方不能传入解析后的条目或覆盖目录字段。

- [x] **Step 1: 写入端到端选择与拒绝测试**

`TemplateValidationTests.setUp` 生成 `self.data = catalog_bytes()`，独立计算 `self.key = v.CatalogIdentity(sha256(self.data).hexdigest(), "checklist-catalog-v1")`，`self.e, self.b = reviews(self.key)`。测试辅助方法 `self.check(*ids: str)` 用当前 `self.key` 逐个构造引用，调用 `v.validate_template`，使用 `self.data`、`filename="a.xlsx"` 和两份当前凭证。`FrozenInstanceError` 来自 `dataclasses`。

```python
def test_preserves_order_display_values_and_immutable_source(self):
    result = self.check(" STRASSE ", "001")
    self.assertIsInstance(result, v.TemplateSelection)
    self.assertEqual(result.identity, self.key)
    self.assertIsInstance(result.items, tuple)
    self.assertEqual([(i.task_id, i.description_cn, i.responsible.value, i.cadence.value,
                       i.sheet_name, i.source_row_number) for i in result.items],
                     [("Straße", "紧固", "maintenance", "weekly", "Checklist - Weekly", 2),
                      ("001", "清洁", "operator", "daily", "Checklist - Daily", 2)])
    self.assertEqual(result, self.check("strasse", "001"))
    with self.assertRaises(FrozenInstanceError):
        result.items[0].task_id = "changed"
    with self.assertRaises(FrozenInstanceError):
        result.items = ()

def test_no_partial_selection_and_stable_positions(self):
    self.assertEqual([(i.code, i.field) for i in self.check().issues], [("empty", "references")])
    ids = ("Straße", " STRASSE ", " ", "1", "001")
    error = self.check(*ids)
    self.assertIsInstance(error, v.ValidationFailure)
    self.assertFalse(hasattr(error, "items"))
    self.assertEqual(error, self.check(*ids))
    self.assertTrue(all(i.reason.strip() for i in error.issues))
    self.assertIn("references[0]", error.issues[0].reason)
    self.assertEqual([(i.code, i.field) for i in error.issues],
                     [("duplicate", "references[1].task_id"), ("blank", "references[2].task_id"),
                      ("unknown", "references[3].task_id")])

def test_reference_must_use_this_exact_version(self):
    for old in (replace(self.key, parser_version="old"), replace(self.key, sha256="0" * 64)):
        refs = (v.TemplateReference(self.key, "001"), v.TemplateReference(old, "M-1"))
        error = v.validate_template(self.data, filename="a.xlsx", engineering=self.e,
                                    business=self.b, references=refs)
        self.assertEqual([(i.code, i.field) for i in error.issues], [("version", "references[1].identity")])
        self.assertFalse(hasattr(error, "items"))

def test_earliest_failed_stage_stops_selection(self):
    self.assertEqual(self.check("M-1", "O-1").items[1].cadence.value, "other")
    self.data = catalog_bytes(description="复查")
    self.assertEqual([i.field for i in self.check("unknown").issues],
                     ["engineering.identity", "business.identity"])
    self.data = catalog_bytes(omit_other=True)
    self.assertEqual([i.code for i in self.check("001").issues], ["catalog"])

def test_valid_preflight_alone_cannot_select_items(self):
    self.e = self.b = None
    result = self.check("001")
    self.assertEqual([(i.code, i.field) for i in result.issues],
                     [("review", "engineering"), ("review", "business")])
    self.assertFalse(hasattr(result, "items"))
```

- [x] **Step 2: 验证失败**

`env DEBUG=true ./.venv/bin/python -B manage.py test apps.maintenance.tests.test_template_validation.TemplateValidationTests --settings=config.test_settings --verbosity 2`

预期缺少 `TemplateReference` 或 `validate_template`，T1 和 T2 的既有接口已能使用。

- [x] **Step 3: 实现唯一公开入口**

在 `apps/maintenance/template_validation.py` 调用 `_read_catalog`，读取失败原样返回。把计算所得身份交给 `_review_issues`，有问题即包装成 `ValidationFailure`。两者均成功后再处理引用。

- 空元组返回 `empty`，字段 `references`。按输入位置从 0 开始依次处理，每项按版本不符、空编号、未知编号、已出现的有效编号的顺序只报首个问题，使用测试中的代码和字段路径，中文原因定位到项目。重复项的原因中写明首次出现的路径，如 `references[0]`。
- 用 `strip().casefold()` 对目录与引用两侧建键。只从目录取原始不可变条目。任何问题都放弃本次选择，全部成功才构造 `TemplateSelection`。不产生批准、写库或派单副作用。

- [x] **Step 4: 验证完整服务与既有预检**

`env DEBUG=true ./.venv/bin/python -B manage.py test apps.maintenance.tests apps.common.tests.test_workbooks --settings=config.test_settings --verbosity 1`

预期三个新测试类和现有目录、工作簿读取测试全部通过。新测试保持默认 SQL 禁用。

- [x] **Step 5: 核对完整回归与迁移**

```bash
env DEBUG=true ./.venv/bin/python -B manage.py test --settings=config.test_settings --verbosity 1
env DEBUG=true ./.venv/bin/python -B manage.py check --settings=config.test_settings
env DEBUG=true ./.venv/bin/python -B manage.py makemigrations --check --dry-run --settings=config.test_settings
```

预期测试无失败或错误，单列后端专用跳过项，系统检查零问题，迁移检查 `No changes detected`。按执行时检出版本核对测试增量，不把工作区旧结果视为新验证。

- [x] **Step 6: 更新状态并核查边界**

在 `STATUS.md` 的当前基线、下一步和验证记录中写入实际接口、测试数、跳过原因和下一项待办，保留真实目录及设备适用性尚未批准的说明。运行 `./scripts/codex-check`、`git diff HEAD --check` 和 `git status --short`。预期前两者通过，新增产品文件只有计划中的服务与测试。若状态文件已有混合改动，先保留状态更新在工作区。

- [x] **Step 7: 提交校验入口和测试**

```bash
git add -- apps/maintenance/template_validation.py apps/maintenance/tests/test_template_validation.py
git diff --cached --check -- apps/maintenance/template_validation.py apps/maintenance/tests/test_template_validation.py
git commit -m "Validate single-template references without partial selections" -- apps/maintenance/template_validation.py apps/maintenance/tests/test_template_validation.py
```

仅当 `STATUS.md` 开始时干净且差异全属本任务时，单独按路径提交状态更新。交接时列出提交、未提交文件和实际验证结果。保留其他本地改动，不推送。

## 本地执行结果

- 目录读取、凭证配对、模板选择分别提交为 `63eba79`、`6aeab9f`、`d81805f`。任务编号为数字或空值时返回 `invalid` 并定位到字段，保留文本编号的前导零。
- 复核发现空迭代器可绕过判空。追加第 12 个测试，确认能复现后改为检查实际选出的项目，修复提交为 `3ec8e17`。
- 工作区专项 30 项全部通过。SQLite 408 项通过、9 项跳过，临时 PostgreSQL 16.15 416 项通过、1 项跳过。仅含已提交文件的 SQLite 回归 381 项通过、8 项跳过。跳过项均为后端专用测试。
- 合并后的独立检出版本共发现 389 项。SQLite 381 项通过、8 项跳过，临时 PostgreSQL 16.15 388 项通过、1 项跳过，均无失败。该基线不含其他本地未提交改动。
- 正式目录、真实审批和设备适用性仍待确认。当前服务不会保存计划、签发批准或生成工单。
