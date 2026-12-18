# Task 12 第十阶段设备级维护豁免 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让工程师依据当前勾选稿记录、订正、重确认或撤回设备级维护豁免理由，交接时可核对当时的依据和今天的缺口。

**Architecture:** 用受保护的历史和独立的稿内最新序号保存决定。先核验第八、九阶段的勾选与复核，再按原判断追溯每条历史。内部服务在现有锁序下重读三个序号并原子追加。

**Tech Stack:** Python 3.12、Django 5.2、PostgreSQL 16、内存 SQLite。使用现有锁定依赖。

**Spec:** [2026-12-18 用户已批准的第十阶段设计](../specs/2026-12-18-asset-maintenance-exemption-design.md)

## Global Constraints

- 只使用合成数据和隔离测试库，不改前两阶段公开接口。279 项仍为候选，70 台设备不导入。
- 仅最新可核实且固定模板未被正式替代的勾选稿可写。未选行不参与，点检独立。不推断设备级理由，不验真引用，不上传附件。
- 草稿理由不批准或激活计划，不影响派工。无正式权限、页面、外部接口、周期、调度、工单、通知、点检派发或 MES 改动。
- 每项先运行失败测试，核对失败原因后实现并重跑。提交仅限本地分支。测试命令中 `$PY` 为已安装锁定依赖的 Python，设置 `DEBUG=true`。以下文件除项目文档外均相对 `apps/maintenance/`。

## Review Focus

- 点检补录的复核没有明确提交维护项，仍能作为更正时的完整维护依据。
- 相同文字、相同账号再次排除一项也使整台设备的旧理由需重确认。
- 任意早期号段缺失时保留可核对摘要，巨大缺口用区间表示。
- 表头被移到同号外稿时两侧都能发现，争议记录只给序号和问题。
- 写入时间等于前条允许，早于任一所用依据则记录与序号同时回滚。

---

### Task 1: 两张空表与保护（E14、E15）

**Files** 修改 `models.py`，新增 `migrations/0008_asset_maintenance_exemption.py`、`tests/test_exemption_storage.py`。

**Interfaces** 复用 `_History`、`AssetPlanVersion`、`ApplicabilityReview`。产出 `ExemptionRecord(version, asset_uuid, draft_number, number, review, review_number, previous, action, actor, created_at, reason, reference, change_reason)` 和 `ExemptionCounter(version, number)`。复核 0 对应空外键。内部批写仅用 `_writer`。

- [x] 1. 编写 `test_upgrade_preserves_reviews`，在 0007 已有真实合成复核时升到 0008，断言 `after == before` 且两表各为 0 行。用 `test_constraints` 和 `test_protection` 检查无效组合、公开改删和受保护关联分别抛出 `IntegrityError`、`ValidationError`、`ProtectedError`。
- [x] 2. 运行 `$PY manage.py test apps.maintenance.tests.test_exemption_storage --settings=config.test_settings`，确认缺少两张表。
- [x] 3. 添加两模型、同稿唯一记录号、正数、前条和文本组合限制及稿级一对一序号。用 `$PY manage.py makemigrations maintenance --name asset_maintenance_exemption --settings=config.test_settings` 生成仅建表和约束的迁移。
- [x] 4. 重跑第 2 步应全绿。执行 `$PY manage.py makemigrations --check --dry-run --settings=config.test_settings` 应无漂移。
- [x] 5. 本地提交 `Add protected per-draft exemption history and independent counters`。

### Task 2: 只读资格、点检缺口和固定依据（E01–E04、E09、E10）

**Files** 新增 `asset_maintenance_exemption.py`、`exemption_results.py`、`tests/test_asset_maintenance_exemption.py`。

**Interfaces** 复用 `_require_asset`、`_require_version`、`_restore_with_items`、`review_for`、`snapshot` 和 `result_for`。产出 `read_exemption(asset_id: UUID, *, draft_number: int | None = None) -> ExemptionResult`。冻结结果包含稿、复核和豁免三号、资格、状态、阻止原因、适用和待确认维护项、已排除依据、待确认点检、当前记录与上稿对照。

- [x] 1. 编写 `test_missing_draft`、`test_operator_only`、`test_mixed_blockers`、`test_selected_exclusions`、`test_replacement`。断言无稿 `(0, 0, 0)` 不写库，点检稿可记录，适用 Other 与待确认同时列出，排除行保留固定标准及原人，待审和驳回可用、正式替代只读。指定错号报 `plan_not_found`，空选择和损坏固定来源不能当仅点检。
- [x] 2. 运行 `$PY manage.py test apps.maintenance.tests.test_asset_maintenance_exemption --settings=config.test_settings`，确认未提供查询。
- [x] 3. 从勾选明细的固定责任分组返回 `ReviewedItem` 元组。无稿提示建稿，旧稿或替代模板标记只读。当前稿或复核不完整时沿用带号异常，禁止回退。
- [x] 4. 重跑第 2 步应全绿，检查读请求只有 SELECT 且结果不可变。
- [x] 5. 本地提交 `Explain maintenance exemption eligibility independently of operator checks`。

### Task 3: 历史还原、独立核验与上稿对照（E06、E08、E09、E13、E15、E16）

**Files** 新增 `exemption_history.py`、`tests/test_exemption_history.py`，扩展 `exemption_results.py`、`asset_maintenance_exemption.py` 及 `applicability_history.py` 的内部校验。

**Interfaces** 用任务 1 模型和任务 2 查询。导出 `exemption_history(asset_id: UUID, *, draft_number: int | None = None) -> ExemptionHistory`、`read_exemption_record(asset_id: UUID, *, number: int, draft_number: int | None = None) -> Record`。历史返回倒序条目、缺号区间和问题。明细包含记录时的排除依据。

- [x] 1. 用私有写入构造已存历史及损坏情形。写 `test_basis`、`test_adjacent_draft`、`test_moved_record`、`test_missing_tail`、`test_independent_decisions`。断言点检补录仍为 `recorded`，同人原文重申变 `reconfirm_required`。无上稿记录不隔稿追溯。错挂双侧脱敏，缺第 2 条撤回时 `missing_ranges == ((2, 2),)`，缺序号行或前条关系错误不显示当前值。
- [x] 2. 运行 `$PY manage.py test apps.maintenance.tests.test_exemption_history --settings=config.test_settings`，确认历史能力缺失。
- [x] 3. 以一次一致读取核对序号、最大号、总数及链，分别查实际归属和独立归属。按复核正序批量核实历史维护行的最后明确判断，允许该次只改点检。历史单条依据损坏仅影响实际依赖，撤回独立核对顺序与身份。完整的当前复核仍走全量校验。
- [x] 4. 在任务 2 结果中按 `(plan_item_id, origin.number)` 整组比对，撤回及受损时清空当前值。仅查上稿最后状态，异常标不可用。重跑第 2 步及第九阶段专项，确认旧点检损坏、旧判断三种依赖和巨大号段均符合设计。
- [x] 5. 本地提交 `Verify exemption chains and restore only the evidence each decision uses`。

### Task 4: 同一事务追加、更正、重确认和撤回（E02–E11、E13–E16）

**Files** 扩展 `asset_maintenance_exemption.py`，新增 `tests/test_exemption_writes.py`。

**Interfaces** 用任务 1–3 的表、资格和历史。产出 `save_exemption(asset_id: UUID, *, draft_number: int, expected_review_number: int, expected_number: int, action: str, actor: AbstractBaseUser, change_reason: str, reason: str = "", reference: str = "") -> ExemptionResult`。动作 `record` 用于初次和撤回后，`correct` 用于当前理由，`reconfirm` 用于依据变化，`withdraw` 仅需变更原因。

- [x] 1. 写 `test_lifecycle`、`test_validation`、`test_conflict`、`test_atomic_counter`、`test_time`、`test_damaged_dependencies`。断言操作号连续、撤回不恢复、失效理由可撤回、已变更依据须重确认。校验字段定位、布尔、越界、账号删除或停用、过期三号和重放。验证历史追加后序号推进失败整笔回滚，早期依据损坏的三种后续写入结果。
- [x] 2. 运行 `$PY manage.py test apps.maintenance.tests.test_exemption_writes --settings=config.test_settings`，确认缺少事务写入。
- [x] 3. 实现 `save_exemption`。锁设备、计划、UUID 有序模板和账号。重读三号，冲突以 `exemption_conflict` 返回 `draft_number, review_number, number`。核实资格、链、操作、文本、时序和 2**31-1 上限。写事件并创建或条件推进独立序号。
- [x] 4. 重跑第 2 步应全绿。确认没有改变勾选稿、复核、点检或工单。
- [x] 5. 本地提交 `Append and withdraw verified draft reasons under the plan locks`。

### Task 5: 真实锁等待、批量查询与验收（E11、E12、E14）

**Files** 新增 `tests/test_exemption_races.py`，扩展 `tests/test_exemption_history.py`。更新 `STATUS.md`、`CONTEXT.md` 和项目待办。

**Interfaces** 调用任务 2–4 服务。复用 `catalog_fixtures.while_locked(first, second)` 与 `race(first, second)`。

- [x] 1. 写 `test_first_save`、`test_correct_withdraw`、`test_operator_race`、`test_maintenance_race`、`test_draft_race`、`test_approval_race` 和 `test_query_growth`。独立连接验证竞争唯一成功、四类先后顺序及已有历史不继承。固定模板数，增加明细、步骤和历史后 SELECT 次数不增加。
- [x] 2. 在隔离 PostgreSQL 执行 `$PY manage.py test apps.maintenance.tests.test_exemption_races apps.maintenance.tests.test_exemption_history`。对新增验证用例做反向检查，确认去掉关键锁或逐行查库会失败。
- [x] 3. 仅在复现失败后调整对应锁序或批量读取。重跑第 2 步应全绿。
- [x] 4. 执行下方两端验收，记录实测数量、跳过原因、回退风险和下一步。
- [x] 5. 本地提交 `Verify exemption races, query bounds and phase ten acceptance`。

## 独立复核后的回归

- [x] E09、E13 用 `test_foreign_claim_never_becomes_the_local_predecessor` 验证两种插入顺序。争议记录脱敏，独立可核实的本稿明细仍按号可查，禁止继续写入。
- [x] E13 用 `test_proven_action_contradiction_breaks_the_chain` 验证两次依据均可查明时，错误的操作关系阻止续编。
- [x] E16 用 `test_withdrawal_does_not_rely_on_old_review_text` 验证旧复核说明损坏时，独立撤回仍有自己的原因与时序。
- [x] E11 用 `test_disabled_actor_cannot_append_even_with_a_stale_user_object` 验证服务锁内核对数据库中的启用状态，保留既有署名。

## 双后端验收

分别在内存 SQLite（命令加 `--settings=config.test_settings`）和隔离 PostgreSQL 16（私有 Unix 套接字、单独临时数据目录、显式 DB 环境变量和 `ALLOWED_HOSTS=testserver,example.test`）运行下列命令。单独启动、探活和停止临时实例。

```sh
$PY manage.py check
$PY manage.py makemigrations --check --dry-run
$PY manage.py test apps.maintenance
$PY manage.py test
./scripts/codex-check
git diff --check main HEAD
```

预期系统检查为零、迁移无漂移、测试无失败且仅跳过另一后端专属用例、项目检查通过、差异无空白错误。最后独立复核整个分支。迁移回退会删除两张表，已有记录需先评估及备份。不推送、不合并、不接触业务库。
