# Task 12 · 跨版本检查目录复核 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让工程师只读比较两个指定的已登记目录，逐项核对增删、描述、责任、频次变化及全部可能改号的候选。

**Architecture:** 复用既有版本表、条目表、`CatalogIdentity`、`ChecklistCatalogItem` 和 `task_key`。仅从两个指定版本构造不可变快照，按规范键比对，再对移除和新增中描述完全相同的项目分组。

**Tech Stack:** 现有 Python 3.12、Django 5.2、内存 SQLite、临时 PostgreSQL 和合成 XLSX，不新增依赖。

**Spec:** [第三阶段设计](../specs/2026-12-17-checklist-catalog-comparison-design.md)，衔接[总体设计 §3.1 和 A02](../specs/2026-12-17-maintenance-template-asset-plan-design.md)。基线为 `main@6569108`。用户已确认本设计和计划，按本会话执行方式实施。

## Global Constraints

- 以指定的基准版和对照版为准，不推断最新版本，不要求已通过审批。可自比，不存在的版本和空版本不能按整版增删处理。
- 只用 `strip().casefold()` 规范化 Task ID，保留文本、大小写和前导零。中文描述比较使用登记值，不再次剪裁、改写、折叠大小写或模糊匹配。
- 保留版本 UUID、摘要、解析规则，保留项目两侧原始展示字段、来源表和行。只读查询，不锁表、不写库、不继承批准、周期、设备关联或执行历史。
- 仅用合成数据与隔离测试库。无新增模型、迁移、命令、页面或导出。识别候选供人工复核，实际裁定及其审批拦截另行设计。

## Review Focus

1. T1　指定版本不存在、缺少一张来源表或规范键与编号矛盾时拒绝整次请求，避免误报整版删除。
2. T1　`Straße` 与 `STRASSE` 对齐，`001` 与 `1` 不对齐。仅行号移动或显示大小写变化不催生业务差异。
3. T1　同号项同时换描述、责任和来源频次，逐项列全，定位到两侧表和行。重复比较、自比、反向比较和不同解析版本均可追溯。
4. T2　两旧号对两新号且中文描述相同，返回含四个编号的完整组，即使责任或频次不同仍然提示。增删数量不变。
5. T2　同号未变项、同号变化项、仅近似的描述不加入改号组。验证全部 SQL 为只读，结果不可改写，不发放批准。

---

## 执行约定

按用户已选的本会话执行方式，用现有虚拟环境。以下命令从第三阶段工作树运行，`PY` 为原工作区虚拟环境解释器的绝对路径，`DEBUG=true`。每步先跑对应失败测试，再实现该行为。只提交指定文件。

### Task 1 · 两版只读差异

**Files**

- 新建 `apps/maintenance/catalog_comparison.py`、`apps/maintenance/tests/test_catalog_comparison.py`。
- 仅读取 `apps/maintenance/{models,catalog_versions,template_validation,checklist_catalog}.py` 的现有接口。测试复用 `apps/maintenance/tests/catalog_fixtures.py`。

**Interfaces**

- `compare_catalog_versions(before_id: UUID, after_id: UUID) -> CatalogComparison`。未知版本抛 `ValidationError(code="catalog_not_found")`，缺表、空白字段或编号键异常抛 `ValidationError(code="catalog_inconsistent")`。
- 冻结数据类 `VersionRef(id: UUID, identity: CatalogIdentity)`、`ItemChange(before: ChecklistCatalogItem, after: ChecklistCatalogItem, fields: tuple[str, ...])`。布尔属性 `description_changed` 提示同号描述需核对。
- 冻结数据类 `CatalogComparison(before: VersionRef, after: VersionRef, added: tuple[ChecklistCatalogItem, ...], removed: tuple[ChecklistCatalogItem, ...], changed: tuple[ItemChange, ...], unchanged_count: int)`。三个序列按规范键升序。字段名固定按 `description_cn`、`responsible`、`cadence` 排列。

- [x] **1. 写失败测试。** 用 `register_catalog` 登记两本合成四表。基准含 Daily 的 `M1`、`001` 和 Weekly 的 `Straße`。对照含 Daily 的 `1`、Weekly 的 `STRASSE` 和 Monthly 的 `M1`。两版保留另外两项。让 M1 从 Daily 第 2 行移到 Monthly 第 3 行并更改责任和描述。

```python
# test_all_changes_are_traceable
report = compare_catalog_versions(old.pk, new.pk)
self.assertEqual([r.task_id for r in report.removed], ["001"])
self.assertEqual([r.task_id for r in report.added], ["1"])
self.assertEqual(report.unchanged_count, 3)
change, = report.changed
self.assertEqual(change.fields, ("description_cn", "responsible", "cadence"))
self.assertTrue(change.description_changed)
self.assertEqual((change.before.sheet_name, change.before.source_row_number), ("Checklist - Daily", 2))
self.assertEqual((change.after.sheet_name, change.after.source_row_number), ("Checklist - Monthly", 3))
```

另测 `test_missing_or_inconsistent` 分别传不存在的 UUID、移除全表条目、破坏保存键，断言准确错误码。`test_direction_identity_and_stability` 断言自比无差异、反向增删互换、文件相同但规则不同仍展示两侧身份、两次调用相等。`test_display_or_position_only` 断言纯位置和大小写变化只计入未变。测试库损坏夹具限定在各自回滚事务中。

- [x] **2. 运行红灯。** `"$PY" -B manage.py test apps.maintenance.tests.test_catalog_comparison --settings=config.test_settings -v 2`，观察缺少服务或行为的失败。
- [x] **3. 实现比较。** 一次读取版本元数据，一次读取两版条目。复核同一侧的规范键和四张表，复用既有枚举和页名对应关系。按两版键集合的差集、交集生成快照与变化字段，忽略纯位置差异。禁止用最后一行覆盖重复键。
- [x] **4. 验证并提交。** 重跑第 2 步及 `"$PY" -B manage.py test apps.maintenance.tests apps.common.tests.test_workbooks --settings=config.test_settings -v 1`，预期零失败，单列 PostgreSQL 专用跳过项。

```sh
git add -- apps/maintenance/catalog_comparison.py apps/maintenance/tests/test_catalog_comparison.py
git diff --cached --check
git commit -m "Compare immutable checklist versions by canonical task ID"
```

### Task 2 · 完整改号候选组和隔离验证

**Files**

- 修改 `apps/maintenance/catalog_comparison.py` 和 `apps/maintenance/tests/test_catalog_comparison.py`。
- 更新 `STATUS.md`、`docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md` 和本计划。

**Interfaces**

- 复用 T1 的公开函数与快照，新增冻结数据类 `RenumberCandidates(description_cn: str, removed: tuple[ChecklistCatalogItem, ...], added: tuple[ChecklistCatalogItem, ...])`。
- `CatalogComparison.renumber_candidates: tuple[RenumberCandidates, ...]` 按描述升序，组内按规范键升序，空结果为 `()`。

- [x] **1. 写失败测试。** 合成旧号 A2、A1 和新号 B2、B1，描述均为“检查油位”。让其中一项职责、频次不同，另放同描述且编号未改的行。

```python
# test_many_to_many_keeps_every_candidate
group, = report.renumber_candidates
self.assertEqual(group.description_cn, "检查油位")
self.assertEqual([r.task_id for r in group.removed], ["A1", "A2"])
self.assertEqual([r.task_id for r in group.added], ["B1", "B2"])
self.assertEqual((len(report.removed), len(report.added)), (2, 2))
```

`test_exact_description_only` 验证仅标点不同不分组、同号变更不抢占候选、一对多全部保留、多组排序稳定。`test_read_only_unapproved_and_frozen` 使用 `CaptureQueriesContext` 验证只有两条 SELECT，登记后未送审仍可比较，审批及决定行数不变，修改结果或其内层字段引发 `FrozenInstanceError`。

- [x] **2. 运行红灯。** 重跑 T1 第 2 步命令，预期缺少候选字段。
- [x] **3. 实现分组。** 只用 T1 的移除和新增元组按中文描述分别建索引，取描述交集，不产生笛卡尔积。不得抵消增删、优选一个匹配或变更旧记录。
- [x] **4. 回归与边界检查。** 重跑 T1 专项，再执行以下命令。预期系统零问题、迁移无变化、测试零失败。分别记录通过与跳过数。

```sh
"$PY" -B manage.py test --settings=config.test_settings -v 1
"$PY" -B manage.py check --settings=config.test_settings
"$PY" -B manage.py makemigrations --check --dry-run --settings=config.test_settings
```

按[第二阶段 T3 第 5 步](2026-12-17-checklist-catalog-review-history.md)建立一次性 PostgreSQL 私有套接字实例，核实数据目录与连接后执行 `"$PY" -B manage.py test apps.maintenance.tests --settings=config.settings -v 2` 及 `"$PY" -B manage.py test --settings=config.settings -v 1`。关闭并核实退出。禁止连接默认业务库。

- [x] **5. 更新状态并提交。** 记录实际数值及尚未实现的人工裁定。完成整分支独立审查，保留本地分支，不自动发布。

```sh
./scripts/codex-check
git diff HEAD --check
git add -- apps/maintenance/catalog_comparison.py apps/maintenance/tests/test_catalog_comparison.py STATUS.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md docs/superpowers/plans/2026-12-17-checklist-catalog-comparison.md
git diff --cached --check
git commit -m "Group every exact-description renumbering candidate for engineer review"
```

## 本地执行结果 · 2026-12-17

- 实现 `compare_catalog_versions`，两次查询返回冻结结果。两个旧号和两个新号可同属一个描述组，保留各自源行及完整增删数。未增加数据库迁移。
- 首次执行未找到比较模块。T1 的 5 项测试通过后，T2 的 3 项测试因候选字段缺失失败。实现分组后 8 项全部通过。整分支审查后新增第 9 项，复现并修复版本追溯信息不全仍返回报告的问题。对两侧分别检查空白或非法摘要、空白解析版本和空白来源引用，9 项均通过。
- SQLite 专项 59 项通过、4 项跳过，全量 410 项通过、12 项跳过。隔离 PostgreSQL 16.15 维护专项 56 项全过，全量 421 项通过、1 项跳过。跳过均为另一后端专用。无系统检查问题、迁移漂移或测试失败。
- 报告仅供复核。尚无人工裁定、跨号关联或审批拦截。仅验证登记数据的结构和字段一致性，不对原工作簿重新验真。
