# Task 12 第七阶段 · 逐设备选项预览 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 设备工程师可以核对一台设备明确勾选的项目、未选同号来源和阻断原因，不保存计划。

**Architecture:** 内部查询服务按 UUID 和生效版读取已核验的模板快照。纯计算模块按规范任务键分组并比较项目内容。返回前批量确认这些版本仍生效。

**Tech Stack:** Python 3.12、Django 5.2、内存 SQLite、隔离 PostgreSQL 16。无新增依赖。

**Spec:** [已批准的第七阶段设计](../specs/2026-12-17-asset-plan-selection-design.md)，设计基线 `520f091`，主线 `121f386`。用户已批准设计并要求编制计划、开始 TDD。

## Global Constraints

- 内部服务使用合成设备和审批记录。只执行 SELECT，不锁行，不读工作簿，不新增表、迁移、页面、API、计划、授权、派单或通知。
- 每个模板最多读取一次完整生效快照。UUID 严格按类型，版号和目录行主键为正整数，拒绝布尔、浮点及数字字符串。仅有显式空序列可作比对来源。
- 只勾一份时未选同号来源显示差异且无需排除理由。勾选多份必须阻断。任何阻断均清空可用项并隐藏汇总，保留可核实的明细和问题。未勾选不表示不适用。
- 返回冻结数据和元组。路径按输入下标从 0 开始，模板项目和步骤位置从 1 开始。按模板输入及模板内部顺序显示，不能依据传入的勾选顺序重排。数据库异常直接传播。
- 下文模块路径相对 `apps/maintenance/`。在仓库根目录设 `export DEBUG=true` 和 `PY=/Users/louiswang/Maintenance/TPM/.venv/bin/python`。PostgreSQL 仅用明确指定的临时私有套接字、库、用户、端口和 `ALLOWED_HOSTS=testserver,example.test,localhost`。

## Review Focus

1. T1 · 缺少勾选序列和显式空序列不可混淆。非法勾选不能降级成提示。
2. T1 · 目录中存在但未收入指定模板的行，以及另一目录的同号行，均不可替代。
3. T2 · 未选来源排在最前面或有三份以上同号来源时，以首个已选来源作比较参照，阻断类别只由已选内容决定。
4. T2 · 步骤重排、少一步和仅验收要求变化都要显示两端值。依据文件不同不产生检查要求冲突。
5. T3 · 快照读取后批准新版时，已选模板阻断，纯比对模板撤下旧差异并提示刷新。

---

### Task 1: 校验单台设备及固定模板来源

**Files:** 新增 `asset_plan_selection.py` 和 `tests/test_asset_plan_selection.py`。复用 `tests/test_template_reviews.py` 的 ReviewFixture 与 `template_reviews.effective_template`。

**Interfaces:** `TemplateChoice(template_id: UUID, number: int, item_ids: tuple[int, ...] | None = None)`。`preview_asset_selection(asset_id: UUID, *, catalog_id: UUID, templates: tuple[TemplateChoice, ...]) -> SelectionPreview`。输入序列兼容列表并立即冻结。结果含 asset、catalog、issues、warnings、items、counts、is_valid。诊断含 code、path、模板标识及重复首位置。候选项带勾选位置、模板来源、目录行 SourceItem、项目验收和有序步骤。

- [x] **1. 先写用例。** P01、P05–P10 覆盖设备改号、未知设备、重放、重复输入、非法类型、空选、模板外行、混用目录、损坏依据、非生效版、Other 和多个错误。检查未选来源失败只提示，无效已选和结构错误阻断。样例断言如下。

```python
# test_asset_identity_and_template_order
self.assertEqual([row.source.item.task_id for row in result.items], ["Straße", "001"])
self.assertEqual(result.asset.id, self.asset.pk)
# test_missing_selection_is_not_comparison
self.assertIn("invalid_selection", [i.code for i in result.issues])
self.assertEqual((result.items, result.counts), ((), None))
```

- [x] **2. 验红。** `"$PY" -B manage.py test apps.maintenance.tests.test_asset_plan_selection --settings=config.test_settings -v 1`。预期模块尚不存在。后续按行为逐次复现缺失校验。
- [x] **3. 实现查询。** 使用 `Asset` 和 `approved_evidence` 核对输入。按模板 UUID 查生效版，校验目录、版号、审批轮次和项目归属。用冻结快照构造分组输入。采用 `invalid_selection`、`duplicate_template`、`duplicate_item`、`unknown_item`、`catalog_mismatch`、`template_changed` 等可定位代码。数据库故障不得捕获成警告。
- [x] **4. 验绿。** 重跑步骤 2，预期全部通过、零系统问题。
- [x] **5. 提交。** 仅提交上述服务和测试，提交说明为 `Validate explicit asset selections against effective template sources`。

### Task 2: 比较同号项目并给出完整预览

**Files:** 新增 `selection_comparison.py`，修改 `asset_plan_selection.py`、`tests/test_asset_plan_selection.py`。

**Interfaces:** 接收 T1 已核实的 `SelectionSource` 序列，纯函数 `compare_selections(sources: tuple[SelectionSource, ...]) -> tuple[TaskGroup, ...]`。每组包含 task_key、选中参照和按输入来源排列的比较结果。每处差异包含字段路径、参照值与对方值。预览新增 groups，成功计数分 operator 和 maintenance。

- [x] **1. 先写用例。** P02–P04、P09、P10 覆盖仅选一方、未选在前、未选同号项与另一已选项共用模板、三份来源、同文重复、异文冲突、同名模板、前导零及 Unicode 规范键。逐一改变验收、步骤四字段、顺序和数量。修正后重试，核对不可变输出。

```python
# test_unchecked_source_only_explains_differences
self.assertTrue(result.is_valid)
self.assertEqual((result.counts.operator, result.counts.maintenance), (1, 1))
# test_unselected_third_source_does_not_change_duplicate_category
self.assertEqual([i.code for i in result.issues], ["duplicate_task"])
# test_selected_step_changes_block_every_item
self.assertEqual([i.code for i in result.issues], ["requirements_conflict"])
self.assertEqual(result.items, ())
```

- [x] **2. 验红。** `"$PY" -B manage.py test apps.maintenance.tests.test_asset_plan_selection --settings=config.test_settings -v 1`。预期未分组或未阻断。
- [x] **3. 实现分组。** 用 `task_key` 按已选项目顺序建组。未选只作提示。差异逐步按字段比较，缺失一端用 None。分开返回可信明细和可用项，不从失败结果计算计数。
- [x] **4. 验绿。** 重跑步骤 2，预期全部通过。
- [x] **5. 提交。** 仅提交两模块与专项测试，提交说明为 `Explain checklist differences and block duplicate selected sources`。

### Task 3: 复核生效版本及查询边界

**Files:** 修改 `asset_plan_selection.py`、`tests/test_asset_plan_selection.py`。新增 `tests/test_asset_plan_selection_races.py`。同步本计划、根目录 `STATUS.md` 与 [总任务表](2026-11-30-equipment-maintenance-backlog.md)。

**Interfaces:** 使用 T1 预览入口和 T2 分组。用 `TemplateReview` 在分组前一次批量复核所有已加载的模板、归属和生效版号。复用真实批准服务，不为测试增加生产回调。

- [x] **1. 先写用例。** P11 用 TransactionTestCase 和第二连接，在最后一份快照读取后批准新版，覆盖已选及比对两种情形。P12 捕获 SQL，改变项目与步骤数量，核对相同查询数、全部为只读、实体数据不变，另测数据库异常传播。

```python
# test_selected_replaced_before_final_check
self.assertEqual([i.code for i in result.issues], ["template_changed"])
self.assertEqual(result.items, ())
# test_comparison_replaced_before_final_check
self.assertTrue(result.is_valid)
self.assertIn("template_changed", [i.code for i in result.warnings])
# test_read_only_query_count
self.assertEqual(len(small), len(large))
```

- [x] **2. 验红。** `"$PY" -B manage.py test apps.maintenance.tests.test_asset_plan_selection_races --settings=config.settings -v 1`。预期两项仍采用旧版。
- [x] **3. 实现最终核对。** 在同一次 SELECT 比对所有生效版号，移除失效内容。保留已选请求的位置，要求刷新。比对时失效只提示。
- [x] **4. 验绿并回归。** 在内存 SQLite 使用 `--settings=config.test_settings`，隔离 PostgreSQL 使用 `--settings=config.settings`。两端分别运行 `"$PY" -B manage.py test apps.maintenance.tests`、`"$PY" -B manage.py test`、`"$PY" -B manage.py check` 和 `"$PY" -B manage.py makemigrations --check --dry-run`，追加对应设置。预期零失败、无漂移，两项并发在 PostgreSQL 实际执行。
- [x] **5. 更新并提交。** 记录两个后端的准确结果、跳过项及后续边界。运行 `./scripts/codex-check`、`git diff --check`，预期均通过。仅提交本任务列出的文件，提交说明为 `Recheck effective versions before returning the read-only preview`。保持本地分支，独立复核后交接。


## 执行记录

- T1 先复现模块缺失和非法输入被接受，完成后 10 项专项通过。
- T2 先复现重复和冲突被放行，完成后累计 17 项专项通过。只选一份时提示其余同号来源，比较结果保留两端值。
- T3 在两个 PostgreSQL 连接中复现旧版被采用及旧差异残留。增加批量核对，排除已替代内容，并在 `item_paths` 中保留失效模板的勾选位置。最后一次核对后仍可能换版。
- [来源、比较与查询测试](../../../apps/maintenance/tests/test_asset_plan_selection.py)覆盖 P01–P10、P12。[并发测试](../../../apps/maintenance/tests/test_asset_plan_selection_races.py)覆盖 P11。均使用合成记录。
- 独立复核发现，模板 UUID 无效时，同条目的版号与行号错误会漏报。补充失败用例后修复，现可一次定位所有独立字段错误。两项并发场景各额外复跑三次，全部通过。
- 最终 SQLite 维护专项 150 通过、14 跳过，全量 508 通过、22 跳过。隔离 PostgreSQL 16.15 维护专项 164 全通过，全量 529 通过、1 跳过。两端各发现 530 项，跳过项为另一后端专用。Django 系统检查零问题，无迁移漂移。
