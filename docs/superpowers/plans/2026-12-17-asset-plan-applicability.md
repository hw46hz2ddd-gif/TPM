# Task 12 第九阶段 · 逐项适用性与排除理由 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 设备工程师对已保存的勾选稿分次复核，追溯判断、依据和排除理由。新稿逐项重新确认。

**Architecture:** 两张受保护的历史表追加完整快照。以勾选稿号和稿内复核序号处理并发。共用第八阶段锁和固定稿核验，按行追溯实际判断，上一稿仅作对照。

**Tech Stack:** Python 3.12、Django 5.2、内存 SQLite、隔离 PostgreSQL 16。不新增依赖。

**Spec:** [已批准的第九阶段设计](../specs/2026-12-17-asset-plan-applicability-design.md)，设计提交 `a5358c0`，第八阶段合并基线 `12c539f`。

## Global Constraints

- 仅内部服务、合成资料和一次性测试库。禁止真实工作簿、业务库、正式身份、豁免决定、周期配置、审批、派单、通知、页面、API 和 MES 改动。保留第八阶段公开接口和完整性校验。
- 每次至少明确提交一行，整次填写一条非空原因。仅同稿未提交行可保持原判断。新稿所有行待确认，旧结论只供对照。读取不可变、只执行 SELECT。写入失败整笔回滚，不吞数据库异常。
- 代码路径相对 `apps/maintenance/`，命令从仓库根执行，预置 `DEBUG=true`、`PY=/Users/louiswang/Maintenance/TPM/.venv/bin/python`。SQLite 用 `--settings=config.test_settings`。PostgreSQL 用 `--settings=config.settings`，明确传入临时私有套接字 DB_HOST、DB_PORT、DB_NAME、DB_USER、DB_PASSWORD 和 ALLOWED_HOSTS。禁止使用默认业务连接。
- 每项先写失败测试再实现。草稿夹具复用 `tests/test_asset_plan_drafts.py` 的 PlanFixture，复核测试集中在 `tests/test_asset_plan_applicability.py`。

## Review Focus

1. R01–R04、R14 · 纯比对及他稿同号条目不可提交。空白、空字符、布尔标识、重复行和混合错误整次拒绝。清空备注仍要统一原因。
2. R02、R09、R13 · 区分默认待确认、明确重申和同稿沿用。第 1 次 M01 损坏时，第 2 次只沿用有效 O02 仍可继续，沿用损坏的 M01 则阻断。
3. R05、R06、R10 · 来源未变也不自动继承，改号或中间稿缺项不跨稿匹配。仅点检或全部排除不产生维护豁免。
4. R07、R08、R11 · 不同账号、不同明细仍竞争同一序号。排除驳回及待审对生效版的误伤。另存和正式换版两种先后均须可解释。
5. R09、R12 · 摘要标出损坏及缺号。读操作无写锁，不逐项查询。新增空表、公开写保护和中断回滚均需实证。

---

### Task 1: 建立复核记录和受保护的明细

**Files:** 修改 `models.py`，新建 `migrations/0007_asset_plan_applicability.py`、`tests/test_asset_plan_applicability.py`。

**Interfaces:** ApplicabilityReview(version, number, actor, created_at, reason, item_count) 和 ApplicabilityItem(review, plan_item, status, note, origin, is_explicit)。origin 为最后明确判断的复核记录外键，默认待确认时为空。独立复核后补入 is_explicit，单独记录本次是否明确提交该行。

- [x] **1. 写 R12 测试。** 在已保存的勾选稿上验证稿内复核号、复核内明细唯一，序号和行数为正，状态枚举和外键保护。验证公开 ORM。
```python
def test_history_is_protected(self):
    with self.assertRaises(ValidationError):
        ApplicabilityItem.objects.all().delete()
    with self.assertRaises(ProtectedError):
        PlanItem._writer.filter(pk=self.row.pk).delete()
```
- [x] **2. 验红。** `"$PY" -B manage.py test apps.maintenance.tests.test_asset_plan_applicability --settings=config.test_settings -v 1`，预期缺少模型。
- [x] **3. 实现。** 继承 _History，各外键用 PROTECT。状态限定 pending、applicable、excluded。用 `"$PY" -B manage.py makemigrations maintenance --name asset_plan_applicability --settings=config.test_settings` 生成迁移，仅建表和约束。
- [x] **4. 验绿。** 重跑步骤 2 及 `"$PY" -B manage.py makemigrations --check --dry-run --settings=config.test_settings`，无失败或漂移。
- [x] **5. 提交。** 仅提交本项文件，说明为 `Protect per-draft applicability reviews and their item origins`。

### Task 2: 读取本稿并分次保存判断

**Files:** 新建 `asset_plan_applicability.py`、`applicability_results.py`、`applicability_history.py`。扩充复核测试。必要时在 `asset_plan_history.py` 提取已核验的稿与明细对，沿用 `asset_plan_drafts.py` 的锁。

**Interfaces:** 在 asset_plan_applicability 暴露 Judgment(plan_item_id, status, note="")、read_applicability(asset_id, *, draft_number=None, review_number=None)、save_applicability(asset_id, *, draft_number, expected_number, changes, actor, reason)。读写均返回冻结的 ApplicabilityResult，含 draft、number、summary、items、分责任统计、未决项目和提示。每行提供固定来源、明细标识、状态、说明和原判断。

- [x] **1. 写 R01–R04、R07、R08、R10、R12、R14 测试。** 两账号逐行保存和重申，改回待确认，清空备注，核对两种责任及 Other 提示。覆盖两种序号、空选、重复行、混合非法行、串稿、失效账号、换版及明细写入异常。
```python
def test_partial_review_retains_the_original_actor(self):
    first = self.review(Judgment(self.m, "excluded", "未安装过滤器"))
    second = self.review(Judgment(self.o, "applicable", "手册第4节"), expected_number=1, actor=self.peer)
    self.assertEqual((first.number, second.number), (1, 2))
    self.assertEqual(second.items[0].origin, first.summary)
```
- [x] **2. 验红。** `"$PY" -B manage.py test apps.maintenance.tests.test_asset_plan_applicability --settings=config.test_settings -v 1`，预期缺少复核接口和行为。
- [x] **3. 实现。** 读取时按固定稿和请求的复核定位。原稿无记录时生成待确认视图。写入按设备、计划、模板 UUID、账号顺序加锁，重验当前稿和序号，拒绝已替代模板。冲突带当前两项序号，校验错误指出输入位置。合并同稿判断，显式提交行记录新来源，追加完整明细。按责任统计，未配置维护计划或 Other 仅提示。
- [x] **4. 验绿。** 双后端重跑步骤 2，核对验证失败无残留、摘要和原判断人准确。
- [x] **5. 提交。** 仅提交本项服务及测试，说明为 `Save partial applicability judgments as complete draft reviews`。

### Task 3: 核验原判断并对照紧邻上稿

**Files:** 修改三个复核模块及复核测试。复用固定稿核验，不改变勾选版本。

**Interfaces:** 增加 applicability_history(asset_id, *, draft_number=None)，返回倒序摘要及缺号范围。read_applicability 和 save_applicability 共用原判断核验。当前稿的 previous 信息与每行判断分开，标出上稿号、复核号、来源变化和不可用原因。

- [x] **1. 写 R05–R09、R12、R13 测试。** 同来源重选、换版、换目录、改号、间隔一稿、设备改号和上稿未复核。用内部写入口模拟错行、未来或循环来源、缺号、损坏明细及缺批准证据。捕获查询检查大小清单。
```python
def test_damaged_prior_row_only_blocks_its_dependents(self):
    self.assertTrue(self.history().reviews[-1].damaged)
    self.assertEqual(self.read().number, 2)
    self.assertEqual(self.review(Judgment(self.m, "pending"), expected_number=2).number, 3)
```
- [x] **2. 验红。** `"$PY" -B manage.py test apps.maintenance.tests.test_asset_plan_applicability --settings=config.test_settings -v 1`，预期尚无历史及对照或无法拦截损坏。
- [x] **3. 实现。** 批量核验目标快照和实际沿用的原判断，要求同稿同项、原行明确提交、状态与说明相同。损坏处给出两项序号和原因。历史摘要单独检查每次并标出缺口。只取上一勾选稿最后一次复核，以同设备稳定任务匹配，不跨越缺项，不复制结论。仅上稿对照损坏时允许本稿继续。
- [x] **4. 验绿。** 重跑步骤 2 和 `"$PY" -B manage.py test apps.maintenance.tests --settings=config.test_settings -v 1`，无失败，仅读取且无逐行查询增长。
- [x] **5. 提交。** 仅提交本项服务及测试，说明为 `Trace actual judgments and compare the preceding draft without inheritance`。

### Task 4: 验证并发、迁移和回归

**Files:** 新建 `tests/test_asset_plan_applicability_races.py`、`tests/test_asset_plan_applicability_migration.py`。从 `tests/test_asset_plan_draft_races.py` 提取共用阻塞观察函数至 `tests/catalog_fixtures.py`。同步本计划、根目录 STATUS.md、[任务表](2026-11-30-equipment-maintenance-backlog.md)和[数据字典](../../data-dictionary/2026-12-03-current-model-baseline.md)。

**Interfaces:** 使用前三项的公开读写接口、原勾选保存和模板批准服务。迁移测试只在一次性测试库执行。

- [x] **1. 写 R11、R12 集成测试。** 两连接、不同账号竞争首存和同序号续存，验证另存勾选及换版各自先后。使用 MigrationExecutor 比对 0006 前后既有记录，确认升级到 0007 两表为空并恢复最新迁移。
```python
def test_concurrent_first_reviews(self):
    self.assertCountEqual(self.compete(0), ["saved", "conflict"])
    self.assertEqual(ApplicabilityReview.objects.count(), 1)
```
- [x] **2. 验证测试有效。** 在隔离副本去掉复核模板锁，使用 PostgreSQL 执行 `"$PY" -B manage.py test apps.maintenance.tests.test_asset_plan_applicability_races --settings=config.settings -v 1`，确认换版竞争能失败，正式分支保留锁。
- [x] **3. 验绿。** 正式实现重跑竞争三轮，运行 `"$PY" -B manage.py test apps.maintenance.tests.test_asset_plan_applicability_migration --settings=config.settings -v 1`，无失败。若复现真实问题先补回归再修复。
- [x] **4. 全量回归。** 按 Global Constraints 分别追加两端设置，运行 `"$PY" -B manage.py test apps.maintenance.tests`、`"$PY" -B manage.py test`、`"$PY" -B manage.py check` 和 `"$PY" -B manage.py makemigrations --check --dry-run`，记录通过及跳过数，无漂移。
- [x] **5. 提交和复核。** 更新验证记录，检查全部 R01–R14、`./scripts/codex-check` 和 `git diff --check`。提交 `Verify applicability review races and migration boundaries`，独立复核全部分支改动。

## 执行和验证记录

- 已按确认的方式在本会话逐项 TDD。初始基线 563 项。模型缺失、复核接口缺失、缺少上一稿对照和错误放行损坏的原判断均先由失败测试复现。见[复核测试](../../../apps/maintenance/tests/test_asset_plan_applicability.py)。
- [并发用例](../../../apps/maintenance/tests/test_asset_plan_applicability_races.py)覆盖首存、同序号不同项、勾选另存及模板批准两种先后。仅在独立副本移除模板锁，两项换版用例按预期失败。正式实现 6 项各通过三轮。
- [迁移用例](../../../apps/maintenance/tests/test_asset_plan_applicability_migration.py)核对 0006 到 0007 的原维护记录和设备编号，新增两表为空。未访问真实工作簿或业务库。
- 独立复核发现同一判断重申后可能错误追溯到更早的账号，以及系统时间回拨时可能保存无法重读的记录。新增 5 项回归先失败再通过。按同稿同明细截至目标序号的最后一次明确提交核对来源，覆盖误指更早的判断、误指本次、丢失待确认判断人。保存时间早于勾选稿或实际沿用的判断时整次回滚，原记录可读且可重试。
- 修复后共新增 36 项。SQLite 维护专项 207 通过、26 跳过，全量 565 通过、34 跳过。隔离 PostgreSQL 16.15 维护专项 233 全通过，全量 598 通过、1 跳过。跳过项均为另一后端专用。两端 Django 系统检查和迁移漂移检查均通过。
- [PR #22](https://github.com/hw46hz2ddd-gif/TPM/pull/22) 复核时用合成数据复现错挂表头导致旧结论重新成为最新结论的问题。表头与完整明细归属冲突时阻止该次读取和续编，摘要只列序号及问题。独立后续复核仍可继续。勾选稿号和复核序号的错误分别定位，复核序号达到数据库上限时拒绝追加。伪造待确认备注的测试已排除其他错误干扰。
- 追加复核用两台单项设备的两种创建顺序复现同号争议并修复。对同号候选先核对本稿唯一表头和明细，错挂的候选只作异常提示，不影响本稿已核实的判断。
- PR 复核期间另增 7 项，较第八阶段共新增 43 项。SQLite 维护专项 214 通过、26 跳过，全量 572 通过、34 跳过。隔离 PostgreSQL 16.15 维护专项 240 全通过，全量 605 通过、1 跳过。两端系统及迁移漂移检查通过。
