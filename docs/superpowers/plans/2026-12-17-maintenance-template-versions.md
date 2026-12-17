# Task 12 · 可复用维护模板草稿 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 设备工程师能保存一份完整的模板草稿，编辑时追加版本，按原目录和步骤读回任一版。

**Architecture:** 用已有目录快照和同轮审批验证来源。四张表保存模板、版本、项目和步骤，保存时锁定模板并核对版号。读写共享内容校验。

**Tech Stack:** Python 3.12、Django 5.2、内存 SQLite、临时 PostgreSQL 16，沿用现有依赖。

**Spec:** [已批准的第五阶段设计](../specs/2026-12-17-maintenance-template-versions-design.md)。基线为 PR #17 合并提交 `e6df036`。用户已确认计划并选择本会话执行和独立复核。

## Global Constraints

- 每版只选同一获批目录的明确行。沿用原 Task ID、责任、来源频次和源坐标。两个责任类别可混用。
- 每项至少一步，每步必填操作、标准、判定和结果要求，项目只保存一次验收要求。所有版本都是完整、可追溯的草稿。
- 仅内部服务、合成数据、隔离库和新增表结构。保留原 XLSX 校验的零 SQL 行为。禁止读取现场文件、写业务库、正式审批、绑定设备、调度和派单。

## Review Focus

1. 同号的另一目录行不能混入。布尔值和浮点数不可代替行主键或版号。T1、T3、T4。
2. 先驳回再补证，保存和读取都要指向真正通过的第二轮。T1、T4。
3. 两个同名模板可以独立选同一行，任一末步写入失败不能留下半份记录。T2、T3。
4. 同版竞争，即使两份输入相同也只能接受一次。T3。
5. 删除末步仍然连续，须靠已存数量识别。读旧版不得跳到新目录。T4。

---

以下 Python 文件相对 `apps/maintenance/`。先设 `export DEBUG=true` 和 `PY=/Users/louiswang/Maintenance/TPM/.venv/bin/python`。下文 SQLite 命令为 `"$PY" -B manage.py test apps.maintenance.tests.test_template_versions --settings=config.test_settings -v 2`。每项仅提交所列路径。

### Task 1 · 校验完整草稿和获批来源

**Files**　新建 `template_drafts.py`、`tests/test_template_versions.py`。复用 `tests/test_catalog_history.py` 的 HistoryFixture。

**Interfaces**　冻结数据类 `StepDraft(action, standard, pass_criteria, result_requirement)`、`ItemDraft(catalog_item_id: int, acceptance, steps: tuple[StepDraft, ...])`、`TemplateDraft(catalog_id: UUID, name, scope, source_ref, source_version, reason, items: tuple[ItemDraft, ...])`，未标类型的参数均为 str。用 `prepare_draft(draft: TemplateDraft) -> PreparedDraft` 返回清理后的 draft、review_id、round_no 及依输入顺序的 sources 元组（SourceItem）。

- [x] **1. 写测试。** `test_second_round_sources` 先驳回再同轮双通过，选周表和日表，断言 `self.assertEqual((prepared.review_id, prepared.round_no), (second.pk, 2))` 和 `self.assertEqual(tuple(s.id for s in prepared.sources), (weekly.pk, daily.pk))`。用表驱动测试覆盖缺审批、未完成、驳回、损坏决定和目录、混版同号、未知或重复行、非法 ID、非元组、空集合及各字段空白。末步错误断言 `self.assertIn("items[0].steps[1].standard", str(error.exception))`。
- [x] **2. 跑 SQLite 命令。** 确认缺少新模块。
- [x] **3. 实现。** 组合 `approved_evidence`、`load_snapshots` 和精确审批轮次。按行主键索引，仅在该版选择。严格检查 UUID、正整数、文本和序列，剔除首尾空白。使用 ValidationError 和 `invalid_draft`、`catalog_unapproved`、`invalid_selection` 或既有目录错误码，标明首个错误字段。
- [x] **4. 复跑 SQLite 命令和原 `apps.maintenance.tests.test_template_validation`。** 均无失败。
- [x] **5. 提交** `Validate complete template drafts against approved catalog rows`。

### Task 2 · 原子保存第一版

**Files**　修改 `models.py`、`tests/test_template_versions.py`。新增 `template_versions.py`、`migrations/0004_template_versions.py`。

**Interfaces**　`create_template(draft: TemplateDraft, *, actor: AbstractBaseUser) -> TemplateVersion`。内部共用 `_append(template: MaintenanceTemplate, number: int, prepared: PreparedDraft, actor: AbstractBaseUser) -> TemplateVersion`。

- [x] **1. 写测试。** `test_create_independent_templates` 同名保存两次，断言 `self.assertNotEqual(first.template_id, second.template_id)`、`self.assertEqual(first.number, 1)`，核对两层顺序、引用、保存人和时间。覆盖未保存账号、普通 ORM 改写、外键保护、唯一约束及非正序号。`test_failed_create_rolls_back` 模拟末批步骤写入抛错，四表计数均为零。
- [x] **2. 跑 SQLite 命令。** 确认缺少模型或保存入口。
- [x] **3. 建表。** 四类继承 `_History`。MaintenanceTemplate 用 UUID 主键。TemplateVersion 保存 template、number、catalog、review、五项文本、created_by、created_at、item_count。TemplateItem 保存 version、position、catalog_item、acceptance、step_count。TemplateStep 保存 item、position 和逐步四字段。所有外键 PROTECT。按设计设四组唯一约束及正整数检查。执行 `"$PY" -B manage.py makemigrations maintenance --name template_versions --settings=config.test_settings` 并检查无数据操作。
- [x] **4. 实现保存。** 在事务内核对 actor、prepare_draft、新建模板并追加第 1 版。由序列生成连续正序号，按父子顺序用私有管理器批量写入。异常回滚。
- [x] **5. 复跑 SQLite 命令及 `"$PY" -B manage.py makemigrations --check --dry-run --settings=config.test_settings`。** 测试通过且无漂移。
- [x] **6. 提交** `Persist complete template versions and protected ordered steps`。

### Task 3 · 追加修订并阻止并发覆盖

**Files**　修改 `template_versions.py` 和 `tests/test_template_versions.py`，新建 `tests/test_template_version_races.py`。

**Interfaces**　`revise_template(template_id: UUID, draft: TemplateDraft, *, expected_number: int, actor: AbstractBaseUser) -> TemplateVersion` 复用 T2 的写入。

- [x] **1. 写测试。** `test_revision_keeps_first` 改名、重排、显式换到另一获批目录，断言 `self.assertEqual((first.number, second.number), (1, 2))` 并检查旧明细。覆盖无目标、错误版号、重复提交、末批异常。用 TransactionTestCase 和 `tests/catalog_fixtures.py` 的 race 竞争同一版，分别提交相同和不同内容，断言 `self.assertCountEqual(outcomes, ["saved", "template_conflict"])`，只有两版且内容完整。
- [x] **2. 跑 SQLite 命令。** 确认缺少编辑入口。
- [x] **3. 实现。** 严格校验目标 UUID 和正整数版号。原子事务中 select_for_update 先锁模板，再读当前最大版号并核对。不存在报 `template_not_found`，过期报 `template_conflict`，重验整份来源再追加。无自动重试覆盖。
- [x] **4. 复跑 SQLite 命令。在已核实的临时 PostgreSQL 运行** `"$PY" -B manage.py test apps.maintenance.tests.test_template_version_races --settings=config.settings -v 2`，确认竞争测试实际执行且无失败。
- [x] **5. 提交** `Serialize template revisions and reject stale saves`。

### Task 4 · 读回固定版本并核验交付

**Files**　修改 `template_versions.py`、`tests/test_template_versions.py`、仓库根下 `docs/data-dictionary/2026-12-03-current-model-baseline.md`、`STATUS.md`、本计划和 `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`。

**Interfaces**　`read_template(template_id: UUID, *, number: int | None = None) -> TemplateSnapshot`。冻结结果含 template_id、number、created_by_id、created_at、prepared。通过 prepared 读取全部内容、来源、目录身份与审批轮次。

- [x] **1. 写测试。** `test_read_pinned_version` 和 `test_read_latest` 断言 `self.assertEqual(read_template(key, number=1).prepared, original)`、`self.assertEqual(read_template(key).number, 2)`。确认冻结、纯 SELECT、增加步骤不增加查询次数。覆盖第二轮、错误目标和版号、来源错配、步骤和项目断号或缺末行、空白字段及审批损坏。
- [x] **2. 跑 SQLite 命令。** 确认缺少读取服务。
- [x] **3. 实现。** 区分未指定和非法版号。按模板取指定版或最新版，按序预取两层明细，核对计数及连续性，复用 T1 并验证固定审批和文本一致性。损坏报 `template_inconsistent`，找不到报 `template_not_found`，无部分返回。
- [x] **4. 验证。** 复跑 SQLite 命令，并分别对 SQLite 和隔离 PostgreSQL 运行 `"$PY" -B manage.py test apps.maintenance.tests` 与 `"$PY" -B manage.py test`，分别追加 `--settings=config.test_settings` 或 `--settings=config.settings`。临时 PostgreSQL 使用独立空目录与私有套接字，显式指定测试连接，验证从 0003 升级保留原目录，结束后停服清理。执行 Django check、迁移漂移检查，要求零失败且记录跳过项。
- [x] **5. 更新数据字典、状态、待办和计划。** 记录四表、迁移回退风险和草稿边界。执行 `./scripts/codex-check` 和 `git diff --check`，预期通过。
- [x] **6. 提交** `Read and verify pinned template snapshots`，对相对 `e6df036` 的完整分支独立复核后再交接。
