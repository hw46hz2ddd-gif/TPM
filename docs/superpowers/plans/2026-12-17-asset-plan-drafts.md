# Task 12 第八阶段 · 逐设备勾选草稿与修订历史 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 设备工程师保存一台设备的有效勾选，隔天继续编辑，能按版追溯原始标准，损坏或并发时不覆盖旧稿。

**Architecture:** 四张新增表保存设备计划、完整修订、稳定的设备任务和精确模板项目引用。写服务锁定设备、计划、模板和账号，重用第七阶段预览。读服务按固定版本重建不可变结果，单独报告正常替代。

**Tech Stack:** Python 3.12、Django 5.2、内存 SQLite、隔离 PostgreSQL 16，不新增依赖。

**Spec:** [用户已批准的第八阶段设计](../specs/2026-12-17-asset-plan-drafts-design.md)。设计基线 `00bc7ab`，第七阶段合并基线 `01c4732`。

## Global Constraints

- 仅限内部服务和合成测试。无真实工作簿或业务库、页面、API、正式权限、审批、豁免、适用性、周期、工单、通知及 MES 变更。
- 仅保存非空且重验通过的完整勾选。不得保存纯比对模板或改写旧稿。以同设备最新修订号处理并发。最新稿损坏先阻断，正常替代可重选或删除旧选项。
- 沿用受保护的历史模型、严格 UUID 和整数校验、标准任务键、固定版和批准证据。所有写入在同一事务内完成，数据库异常原样传播。
- 以下代码文件相对 `apps/maintenance/`。命令在仓库根运行，预设 `DEBUG=true`、`PY=/Users/louiswang/Maintenance/TPM/.venv/bin/python`。SQLite 使用 `--settings=config.test_settings`。PostgreSQL 使用 `--settings=config.settings`，显式指定一次性私有 DB_HOST 套接字、DB_PORT、DB_NAME、DB_USER 和测试 ALLOWED_HOSTS。禁止使用默认业务连接。

## Review Focus

1. D01–D04 · 同一模板部分勾选时仅保存选中行。纯比对失效只提示，结构错误和非法行仍阻断。
2. D05–D08 · 按设备 UUID 和规范键复用任务身份，旧稿保留原版标准。有待审新版不影响旧生效版。
3. D09 · 正常替代允许重选。最新稿缺明细、错归属、断审批链时，即使全量重选也不能绕过。
4. D10–D12 · 账号删除、失败重试和双连接竞争均不留半稿。锁按 UUID 排序，输出按用户顺序。
5. D13 · 无回填，公开 ORM 拒绝改写，读取只执行 SELECT，同模板增加项目或步骤不增加查询次数。

---

### Task 1: 建立可追溯的四张历史表

**Files:** 修改 `models.py`，新增 `migrations/0006_asset_plan_drafts.py`、`tests/test_asset_plan_drafts.py`。测试复用 `tests/test_asset_plan_selection.py` 的 SelectionFixture。

- [x] **1. 先写 D13 测试。** 建立一份最小历史，检查设备唯一、计划内修订号、设备任务规范键、修订内任务与位置各自唯一，正数约束和外键保护。逐个测试四表的公开 ORM 写入口。

```python
with self.assertRaises(IntegrityError), transaction.atomic():
    AssetPlan._writer.bulk_create([AssetPlan(asset=self.asset)])
with self.assertRaises(ValidationError):
    PlanItem.objects.all().delete()
```

- [x] **2. 验红。** `"$PY" -B manage.py test apps.maintenance.tests.test_asset_plan_drafts --settings=config.test_settings -v 1`。预期缺少模型或约束。
- [x] **3. 实现约束。** 四表继承 _History。AssetPlan 一对一保护 asset。AssetPlanVersion 存 plan、number、catalog、review、created_by、created_at、reason、item_count。AssetTask 存 asset 与 task_key。PlanItem 存 version、task、template_item、position。执行 `"$PY" -B manage.py makemigrations maintenance --name asset_plan_drafts --settings=config.test_settings`，核对只新建空表及约束。
- [x] **4. 验绿。** 重跑步骤 2，再运行 `"$PY" -B manage.py makemigrations --check --dry-run --settings=config.test_settings`。预期全部通过、无漂移。
- [x] **5. 提交。** 仅提交模型、迁移及测试，说明为 `Protect per-asset plan draft history and task identities`。

### Task 2: 原子保存首次勾选

**Files:** 新增 `asset_plan_drafts.py`，扩充 `tests/test_asset_plan_drafts.py`。复用 `asset_plan_selection.py` 和现有账号校验。

**Interface:** `save_asset_plan_draft(asset_id, *, catalog_id, templates, expected_number, actor, reason)` 返回冻结结果，含 asset、summary、items、warnings。summary 包含 number、catalog_id、round_no、created_by_id、created_at、reason 和 item_count。预览失败使用携带原 preview 的 ValidationError 子类，版本冲突提供 current_number。

- [x] **1. 先写 D01、D03、D04、D10。** 混合责任、反序输入、空比对、缺证据、跨目录、重复冲突、仅点检和 Other。无效版本号、空白及空字符原因、失效账号、明细批量插入异常时断言四表无残留。

```python
result = self.save(self.choice, comparison, expected_number=0)
self.assertEqual(result.summary.number, 1)
self.assertEqual(PlanItem.objects.count(), 1)
self.assertEqual(AssetTask.objects.count(), 1)
```

- [x] **2. 验红。** `"$PY" -B manage.py test apps.maintenance.tests.test_asset_plan_drafts --settings=config.test_settings -v 1`。预期缺少写入口及相应校验。
- [x] **3. 实现首次保存。** 冻结输入、校验元数据，按设备、计划、模板 UUID 升序、账号加锁。首存 0。锁内按原顺序重跑 preview_asset_selection。按模板 UUID、固定版号和目录行精确解析模板项目，核对轮次、位置、任务键。只写通过的选中项，原子追加任务和连续明细。
- [x] **4. 验绿。** 重跑步骤 2，预期结构错误完整保留，纯比对警告不入库，故障回滚。
- [x] **5. 提交。** 仅提交服务及测试，说明为 `Save validated checklist selections atomically for one asset`。

### Task 3: 按固定版重开、追溯和续编

**Files:** 新增 `asset_plan_history.py`，修改 `asset_plan_drafts.py`、`tests/test_asset_plan_drafts.py`。需要时在 `asset_plan_selection.py`、`template_reviews.py` 提取共享核验函数，保持原接口。

**Interfaces:** `read_asset_plan_draft(asset_id, *, number=None)` 返回设备、修订摘要、可重传的 templates、items、groups 和 replacements。替代记录含 template_id、number、current_number。`asset_plan_history(asset_id)` 返回按修订倒序的只读摘要元组。修订缺失、版本冲突、完整性错误单独分类。

- [x] **1. 先写 D02、D05–D10、D13。** 历史顺序、改设备号、移除再选、明确换目录、模板换版、同内容追加、重放、旧稿只读。分别破坏最新稿明细、任务归属和审批链，凭正确号全量提交仍失败。模拟恢复后可续编。比较单模板大小清单的 SQL，验证 SELECT-only。

```python
self.assertEqual([s.number for s in asset_plan_history(self.asset.pk)], [2, 1])
self.assertEqual(read_asset_plan_draft(self.asset.pk, number=1).items[0].number, 1)
self.assertEqual(read_asset_plan_draft(self.asset.pk).summary.number, 2)
```

- [x] **2. 验红。** `"$PY" -B manage.py test apps.maintenance.tests.test_asset_plan_drafts --settings=config.test_settings -v 1`。预期尚无读取、历史核验与续编行为。
- [x] **3. 实现读取与续编。** 分批读取固定项目与步骤，按模板分组核验原版批准链、目录和任务归属，批量判断替代。将最新稿与请求中有勾选的模板一起排序上锁。校验最新稿完整后追加完整新稿，复用同设备同键任务。损坏时返回修订号和原因，摘要可查。
- [x] **4. 验绿。** 重跑步骤 2 和 `"$PY" -B manage.py test apps.maintenance.tests --settings=config.test_settings -v 1`。预期无失败，跳过 PostgreSQL 专用验证。
- [x] **5. 提交。** 仅提交读写服务和测试，说明为 `Reopen pinned asset selections and guard draft revisions`。

### Task 4: 验证真实并发、迁移及整体回归

**Files:** 新增 `tests/test_asset_plan_draft_races.py`、`tests/test_asset_plan_draft_migration.py`。如复现并发问题，修正 `asset_plan_drafts.py`。更新本计划、根目录 STATUS.md、[总任务表](2026-11-30-equipment-maintenance-backlog.md)和[数据字典](../../data-dictionary/2026-12-03-current-model-baseline.md)。

- [x] **1. 写 D11–D13 集成测试。** PostgreSQL TransactionTestCase、不同账号和真实独立连接。并发首存、同版续编、反序引用及保存与批准两种先后。迁移测试仅在一次性测试库验证 0005 到 0006 保留旧记录、四张表无回填，结束恢复最新迁移。

```python
self.assertCountEqual(outcomes, ["saved", "plan_conflict"])
self.assertEqual(AssetPlanVersion.objects.count(), 1)
```

- [x] **2. 核对测试有效性。** `"$PY" -B manage.py test apps.maintenance.tests.test_asset_plan_draft_races apps.maintenance.tests.test_asset_plan_draft_migration --settings=config.settings -v 1`。在临时副本禁用关键保护验证竞争测试能失败，真实分支保留保护。出现产品缺陷先保留失败证据。
- [x] **3. 验证写入次序。** 锁竞争有超时，核对胜方内容、败方错误及最终引用。仅修复可复现缺陷。正常实现下重跑步骤 2，预期全部通过，再复跑竞争场景三轮。
- [x] **4. 回归。** 两端各自按 Global Constraints 追加设置，运行 `"$PY" -B manage.py test apps.maintenance.tests`、`"$PY" -B manage.py test`、`"$PY" -B manage.py check` 和 `"$PY" -B manage.py makemigrations --check --dry-run`。记录通过和跳过数，无系统问题和迁移漂移。
- [x] **5. 更新并提交。** 核对 D01–D13 和边界，运行 `./scripts/codex-check` 与 `git diff --check`。提交说明为 `Verify asset draft races and migration boundaries`。在本地分支独立复核并交接。

## 执行记录

2026-12-17，在本会话依次执行四项任务。使用合成数据与一次性测试库，未访问业务库或真实工作簿。

- 模型、首存、读取和续编分别先复现缺少模型、缺少服务、历史核验未阻止损坏稿续编等失败，再实现并复跑。[草稿测试](../../../apps/maintenance/tests/test_asset_plan_drafts.py)覆盖 D01–D10 及 D13 的 ORM 与读取约束。
- [并发测试](../../../apps/maintenance/tests/test_asset_plan_draft_races.py)覆盖 D11–D12。仅在一次性副本去掉模板锁，6 项中有 3 项如预期失败。正式实现 6 项全部通过，额外复跑三轮均通过。
- [迁移测试](../../../apps/maintenance/tests/test_asset_plan_draft_migration.py)覆盖 D13。核对 0005 到 0006 前后的维护记录和设备编号，四张新表均为空。
- SQLite 专项通过 173 项，跳过 20 项。全量通过 531 项，跳过 28 项。隔离 PostgreSQL 16.15 专项通过 193 项，全量通过 558 项，跳过 1 项。跳过项均为另一后端专用。两端系统检查和迁移漂移检查通过。

### PR #21 复核补充

以内部写入口模拟来源错配和修订断号。四项回归先确认原实现会放行，再核对修复结果。读取及续编只接受保存时已获批且尚未被替代的版本。批准与保存记录到同一时刻时，允许相等。首存遇到未来的批准时间整笔回滚。修订缺号阻止读取缺口之后的明细和续编，仍可定位摘要、查看缺口前的完整旧稿。

复核后 SQLite 专项 177 通过、20 跳过，全量 535 通过、28 跳过。隔离 PostgreSQL 16.15 专项 197 全通过，全量 562 通过、1 跳过。两端均无系统检查问题或迁移漂移。
