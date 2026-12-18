# Task 12 · 维护模板送审与替代 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让工程师对明确指定的模板版本送审、批准或驳回，旧版在新版通过前持续生效。

**Architecture:** 复用已有模板主记录锁与不可变的保存版本。新增送审记录和独立决定，以受约束的送审状态表示待审、驳回、生效和已替代。没有送审记录的版本为草稿。

**Tech Stack:** Python 3.12、Django 5.2、内存 SQLite、隔离 PostgreSQL 16，无新增依赖。

**Spec:** [已批准的第六阶段设计](../specs/2026-12-17-maintenance-template-review-design.md)，基线为 PR #18 合并提交 `c17b860`。用户已批准计划，选择本会话执行和独立复核。

## Global Constraints

- 只允许最新草稿送审，每版一次，待审暂停编辑，驳回后明确复制新稿。编写、送审和决定可由同一账号分别完成。
- 所有写操作先校验已保存账号，事务内先锁模板。严格校验 UUID、正整数版号、布尔决定、非空文本。保存时间带时区。
- 仅合成数据和隔离库。保留目录双审批、原始内容和原查询语义。禁止生产操作、角色授权、发布入口、设备计划或调度。

## Review Focus

1. T1　旧编辑入口和漏传版号都不得绕过待审冻结。模板之间互不影响。
2. T2　迟到的同版批准或驳回不能误处理下一次送审。来源损坏或基准过期只允许针对原待审稿驳回。
3. T2　最后写决定失败须恢复旧生效版和原待审状态，不留半条历史。
4. T3　复制时保留原目录和有序内容，重记原因、时间和人员，不复制审批结果。旧未送审稿仍可查但不可恢复送审。
5. T4　同一版并发批准、批准与驳回、送审与编辑竞争各只有一个成功，无重复决定或多份生效版。

---

下列代码路径相对 `apps/maintenance/`。在第六阶段工作区设 `export DEBUG=true` 和 `PY=/Users/louiswang/Maintenance/TPM/.venv/bin/python`。SQLite 专项命令为 `"$PY" -B manage.py test apps.maintenance.tests.test_template_reviews --settings=config.test_settings -v 2`。每次仅提交该项列明文件。

### Task 1 · 保存送审事实并冻结模板

**Files**　修改 `models.py`、`template_versions.py`。新增 `migrations/0005_template_reviews.py`、`template_reviews.py`、`tests/test_template_reviews.py`。

**Interfaces**　复用 TemplateFixture、第五阶段 read_template。抽出 `_locked_latest(template_id: UUID, number: int) -> TemplateVersion`，锁主记录再读最新版本并核对版号。新增 `submit_template(template_id: UUID, *, number: int, actor: AbstractBaseUser, reference: str) -> TemplateReview`。

- [x] **1. 写测试。** `test_submit_freezes_latest` 断言 `self.assertEqual((review.status, review.version_id, review.baseline_id), ("pending", first.pk, None))`，核对人、时间、引用，阻止重复送审及原 revise_template 入口。覆盖未送审旧稿、无效参数、损坏内容、不同模板、普通 ORM 写入保护及数据库唯一约束。
- [x] **2. 跑 SQLite 专项。** 预期缺少送审模型或服务。
- [x] **3. 新增两个 _History 模型。** TemplateReview 保存 template、唯一 version、可空 baseline（原生效 TemplateVersion）、submitted_by、submitted_at、reference、status。状态限制 pending、effective、rejected、superseded，按模板分别限制一份待审和一份生效。TemplateDecision 保存唯一 review、passed、actor、decided_at、reason、reference。外键均 PROTECT。运行 `"$PY" -B manage.py makemigrations maintenance --name template_reviews --settings=config.test_settings`，核查只建表和约束。
- [x] **4. 实现送审。** 在模板锁内拦截已经送审或存在待审的编辑和送审请求。通过 read_template 指定版号复核来源，记录当时生效版。目标缺失报 template_not_found，版号或状态冲突报 template_conflict，数据损坏报 template_inconsistent。
- [x] **5. 复跑 SQLite 专项和原 `apps.maintenance.tests.test_template_versions`。** 两组均无失败。
- [x] **6. 提交** `Freeze the latest template draft on submission`。

### Task 2 · 原子批准、驳回和替代

**Files**　修改 `template_reviews.py`、`tests/test_template_reviews.py`。

**Interfaces**　`decide_template(template_id: UUID, *, number: int, passed: bool, actor: AbstractBaseUser, reason: str, reference: str) -> TemplateDecision`，复用 T1 锁及送审记录。

- [x] **1. 写测试。** `test_same_actor_approval` 断言三步可同人，另测不同账号及理由、证据、时间。验证首次生效、替代、驳回和重放。构造两份合成历史验证 `self.assertEqual((old.status, new.status), ("superseded", "effective"))`。覆盖基准失效、跨模板、来源损坏和非法结论。模拟末次写决定失败，刷新后断言 `self.assertEqual((old.status, new.status), ("effective", "pending"))`。
- [x] **2. 跑 SQLite 专项。** 预期缺少决定入口。
- [x] **3. 实现。** 只处理明确目标的待审记录。批准前核对归属、提交依据、旧生效记录及其决定、基准和目标内容。先将原生效转已替代，再更新目标，最后记录决定。驳回只结束目标送审，允许来源异常或同模板基准过期时驳回。禁止跨模板关联。失败整体回滚。
- [x] **4. 复跑 SQLite 专项。** 无失败。
- [x] **5. 提交** `Record template decisions and replace the effective version atomically`。

### Task 3 · 另起草稿和只读追溯

**Files**　修改 `template_reviews.py`、`tests/test_template_reviews.py`。

**Interfaces**　`copy_template_draft(template_id: UUID, *, number: int, actor: AbstractBaseUser, reason: str) -> TemplateVersion` 使用 T1 锁及原 _append。`template_status(template_id: UUID, *, number: int) -> TemplateStatus` 返回冻结状态及送审、决定事实，含基准版号、参与者、时间、依据和理由。`effective_template(template_id: UUID) -> TemplateSnapshot | None` 按生效版本读取。

- [x] **1. 写测试。** `test_reject_copy_edit_replace` 通过 V1，驳回 V2，复制 V3，编辑 V4。断言 `self.assertEqual(effective_template(key).number, 1)`，V4 通过后为 4，四版状态依次为 superseded、rejected、draft、effective。核对复制前后来源、顺序、内容、操作者和理由。覆盖提前复制、迟到请求、损坏决定、无生效版、无模板及只读 SQL。
- [x] **2. 跑 SQLite 专项。** 预期缺少复制或查询入口。
- [x] **3. 实现。** 仅复制最新生效或已驳回版本，固定读取并复用校验后的内容，仅改原因及保存元数据。按模板和版号查事实，校验归属、状态和结论。未生效返回 None，未知模板报错，原 read_template 默认仍查最新保存稿。
- [x] **4. 复跑 SQLite 专项。** 无失败。
- [x] **5. 提交** `Copy reviewed templates into fresh drafts and expose review history`。

### Task 4 · PostgreSQL 并发验证与交接

**Files**　新增 `tests/test_template_review_races.py`，更新根目录 `STATUS.md`、`docs/data-dictionary/2026-12-03-current-model-baseline.md`、本计划与 `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`。

**Interfaces**　复用 T1 至 T3 服务、TransactionTestCase 和 `tests/catalog_fixtures.py` 的 race。

- [x] **1. 增加并发回归。** `test_submit_vs_edit`、`test_approve_vs_reject`、`test_duplicate_approval` 均断言 `self.assertCountEqual(outcomes, ["saved", "template_conflict"])`。再次查询确认胜方内容、待审、生效与决定数量。此步验证前三项已实现的锁，不人为删除保护。
- [x] **2. 运行** `"$PY" -B manage.py test apps.maintenance.tests.test_template_review_races --settings=config.settings -v 2`。仅用显式配置的临时 PostgreSQL 私有套接字，三项实际执行并通过。验证 0004 升级到 0005 后旧稿内容未变、无虚构审批。
- [x] **3. 完整回归。** 在 SQLite 和隔离 PostgreSQL 分别跑 `"$PY" -B manage.py test apps.maintenance.tests` 和 `"$PY" -B manage.py test`，分别追加 `--settings=config.test_settings` 和 `--settings=config.settings`，记录通过及跳过数。运行 Django check 和 makemigrations --check --dry-run，要求零失败、无漂移，停服清理。
- [x] **4. 更新字典与状态。** 记录表关系、回退风险、测试范围和未开放的生产能力。执行 `./scripts/codex-check` 及 `git diff --check`，均须通过。
- [x] **5. 提交** `Verify concurrent template reviews and document the lifecycle`，按 `c17b860..HEAD` 做独立复核。
