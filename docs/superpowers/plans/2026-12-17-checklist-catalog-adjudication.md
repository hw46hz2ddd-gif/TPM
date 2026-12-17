# Task 12 · 目录编号裁定与审批拦截 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 让工程师对历史编号、可能改号和人工发现的冲突留下裁定，阻止未解决、已过期或被确认有误的目录获得批准。

**Architecture:** 复用已登记快照与既有送审轮次。按业务通过顺序冻结每轮历史，纯函数生成可复核事项，服务端按同一边界重算并校验追加的裁定。工程和业务通过共用校验，负向裁定与工程驳回同事务完成。

**Tech Stack:** 现有 Python 3.12、Django 5.2、内存 SQLite、临时 PostgreSQL 16、合成 XLSX，不新增依赖。

**Spec:** [用户已批准的第四阶段设计](../specs/2026-12-17-checklist-catalog-adjudication-design.md)。基线 [PR #16](https://github.com/hw46hz2ddd-gif/TPM/pull/16) 的合并提交 `f375469`。已获用户确认，按本会话方式执行。

## Global Constraints

- 四张静态表、`strip().casefold()`、原始展示值与前导零、中文描述精确相等。每号取全部已批准目录中的最后一次获批记录。草稿、驳回与待审版本不进入历史。
- 同号描述变动或停用后重现按号复核，可能改号按描述整组复核。系统不配对，人工指出冲突只能驳回。未解决不能通过，已确认的冲突禁止原版本重送。换文件后由工程师核实更正。
- 保留先工程后业务的同轮双通过、公开 ORM 写保护与禁止历史继承。仅内部服务和模拟凭证。禁止访问业务库或真实资料、回填历史、增加审批入口、生成计划或工单。
- 每次提交仅暂存列明的文件。使用已有主工作区虚拟环境，命令在第四阶段工作树执行。新迁移仅在隔离测试库验证。

## Review Focus

1. T1　重现且改描述仅一项。若还命中另一旧号的改号组，则两种事项必须都保留。
2. T1　同一版本同一表行对应两个规范键拒绝。不同工作表或不同版本行号相同合法。
3. T2　登记顺序与批准顺序相反，最新批准版本中已删除某号。早期最近获批值仍能复原。损坏的已批准记录不能被忽略。
4. T3　改号与描述同时变化时可人工驳回。原版本禁止补证重送，新文件不自动继承驳回，需人工核实。
5. T4　两个版本同时争取首个业务批准时仅一个成功。旧轮次能主动驳回、重送，历史已批准凭证不漂移。

---

## 文件及执行约定

以下代码路径相对 `apps/maintenance/`。T1 负责快照与规则，T2 负责批准历史与送审边界，T3 负责裁定与审批，T4 负责并发和回归。每步先写行为测试，观察预期失败后再实现。测试复用 `tests/catalog_fixtures.py` 的四表及 `race`，并复用 `tests/test_catalog_comparison.py` 的多行工作簿构造器。

```sh
export DEBUG=true
PY=/Users/louiswang/Maintenance/TPM/.venv/bin/python
```

### Task 1 · 追溯历史并生成确定的复核事项

**Files**　修改 `catalog_comparison.py` 的快照读取，新增 `catalog_identity.py` 和 `tests/test_catalog_identity.py`。

**Interfaces**　在 `catalog_comparison.py` 用冻结的 `SourceItem(id: int, version: VersionRef, item: ChecklistCatalogItem)` 保存行。新增 `load_snapshots(ids: set[UUID]) -> dict[UUID, dict[str, SourceItem]]`，沿用第三阶段的两次查询及错误码。在 `catalog_identity.py` 新增 `identity_cases(review_id: int, history: tuple[dict[str, SourceItem], ...], current: dict[str, SourceItem]) -> tuple[IdentityCase, ...]`。历史从早到晚。冻结的 `IdentityCase` 含 `key: str`、`kind: str`、`reasons: tuple[str, ...]`、`before` 与 `after` 两个来源元组。

- [x] **1. 写失败测试。** `test_returned_and_renumbered` 使用 V1 的 M1“清洁”、V2 的 A1“检查油位”、V3 的 M1“检查油位”，V2 不含 M1，V3 不含 A1。其余表不变。

```python
same, group = identity_cases(7, (v1, v2), v3)
self.assertEqual((same.kind, same.reasons), ("same_id", ("returned", "description_changed")))
self.assertEqual(same.before, (v1["m1"],))
self.assertEqual((group.kind, group.before, group.after), ("renumber", (v2["a1"],), (v3["m1"],)))
self.assertNotEqual(same.key, identity_cases(8, (v1, v2), v3)[0].key)
```

`test_complete_groups` 验证同描述 A1、A2 对 B1、B2 全部保留，旧号即便提前停用仍出现，标点不同不入组。`test_no_identity_change` 覆盖首版、单纯换责任、频次、行号、大小写及 `001` 和 `1` 不合并。`test_duplicate_coordinate` 用同版同表两个不同键共用行号，断言 `catalog_inconsistent`，跨表及跨版可用。

- [x] **2. 验证失败。** `"$PY" -B manage.py test apps.maintenance.tests.test_catalog_identity --settings=config.test_settings -v 2`，预期缺模块或新行为。
- [x] **3. 实现。** 将校验与行主键读取集中到快照层，保持 `compare_catalog_versions` 的接口和两条 SELECT。按批准顺序覆盖同一规范键，用最后整版判断重现。旧候选为历史键减本版键，新候选为本版键减上版键。先按规范键列同号事项，再按描述列整组，组内按规范键排序。标识取紧凑 JSON 数组 `[1, review_id, kind, reasons, before_ids, after_ids]` 的 UTF-8 SHA-256，组原因固定 `("exact_description",)`。
- [x] **4. 验证通过。** 重跑第 2 步及 `"$PY" -B manage.py test apps.maintenance.tests.test_catalog_comparison --settings=config.test_settings -v 1`，新增和原有 9 项比较测试均零失败。
- [x] **5. 提交。** 仅提交本任务列明的三个文件，提交信息 `Build traceable identity cases from approved catalog snapshots`。

### Task 2 · 固定送审边界并保护批准历史

**Files**　修改 `models.py`、`catalog_reviews.py`，新建 `catalog_history.py`、`migrations/0003_catalog_adjudication.py`、`tests/test_catalog_history.py`。

**Interfaces**　保留 `start_review`、`record_decision`、`approved_evidence` 签名。新增 `lock_catalog_history() -> None`、`latest_approval_id() -> int | None` 及 `review_cases(review_id: int) -> tuple[IdentityCase, ...]`。只读重建使用本轮保存的截至位置。底层 `review_scope(review: CatalogReview) -> ReviewScope` 返回 `cases`、按规范键索引的 `last_seen` 和 `current`，供 T3 验证人工举证。避免反向导入审批服务。

- [x] **1. 写失败测试。** `test_approval_order_and_gap` 先登记后批准的版本含 M1“润滑”，先批准的版本含 M1“清洁”，最新整版无 M1。用旧规则完整批准夹具建立历史，并加入更晚驳回及待审的干扰项。

```python
self.assertEqual(review.baseline_id, latest_business.pk)
self.assertEqual(review.identity_rule, 1)
case, = review_cases(review.pk)
self.assertEqual(case.before[0].item.description_cn, "润滑")
self.assertEqual(case.reasons, ("returned",))
```

`test_first_and_legacy_rounds` 断言首轮无基准，旧已批准凭证仍可读，旧待审只能驳回。`test_corrupt_approval` 破坏已批准轮证据或制造批准后又送审的矛盾，断言 `catalog_inconsistent` 且送审零写入。`test_stale_round` 覆盖另一版先获批后，旧轮工程或业务通过均报 `baseline_changed`，可按当前阶段驳回后重送。

- [x] **2. 验证失败。** `"$PY" -B manage.py test apps.maintenance.tests.test_catalog_history --settings=config.test_settings -v 2`，预期缺历史服务或边界字段。
- [x] **3. 增加结构。** `CatalogReview.identity_rule` 为可空正整数，`baseline` 为可空受保护的 `CatalogDecision` 外键。旧轮两字段为空，新轮规则 1。新增继承 `_History` 的 `CatalogAdjudication`，含受保护的 `review`、`actor`，`case_key` 64 位十六进制、`kind`、`outcome`、`sources` 和 `pairs` 两个 JSON 字段、`reason`、`reference` 和 `decided_at`。来源存有序的 before、after 条目主键列表，已确认配对仅作负向证据。约束轮次与标识唯一，限制类别与结论合法组合。执行 `"$PY" -B manage.py makemigrations maintenance --name catalog_adjudication --settings=config.test_settings`，检查只有结构变动。
- [x] **4. 实现边界。** PostgreSQL 在现有事务内先执行 `SELECT pg_advisory_xact_lock(1414548736, 12)` 再锁本次版本，所有送审及决定沿用同一顺序。SQLite 保持原事务。以成功业务决定主键递增为批准顺序。批量读取轮次、决定与快照，校验同轮完整证据，排除未批准项。拒绝未知规则或基准引用矛盾。旧待审通过报 `legacy_review`。通过前校验基准和待核项，未裁定报 `identity_unresolved`，普通驳回保留原顺序。历史查询只看该轮之前的批准。
- [x] **5. 验证通过。** 重跑第 2 步及 `"$PY" -B manage.py test apps.maintenance.tests --settings=config.test_settings -v 1`，仅允许 PostgreSQL 专用跳过。
- [x] **6. 提交。** 仅提交 T2 文件，提交信息 `Freeze approved catalog history at submission and reject stale passes`。

### Task 3 · 追加工程裁定并在两个阶段校验

**Files**　新建 `catalog_adjudication.py` 和 `tests/test_catalog_adjudication.py`，修改 `catalog_history.py`、`catalog_reviews.py`。复用 T1、T2 接口。

**Interfaces**　`record_adjudication(review_id: int, *, case_key: str | None, outcome: str, actor: AbstractBaseUser, reason: str, reference: str, pairs: tuple[tuple[int, int], ...] = ()) -> CatalogAdjudication`。空标识仅指显式 `None`，表示人工指出。键为服务端复算值。`require_resolved(review: CatalogReview) -> None` 供两阶段及历史凭证复核。服务通过共用的事务内决定写入函数完成驳回，避免循环导入。

- [x] **1. 写失败测试。** `test_group_clearance` 先尝试工程通过，断言 `identity_unresolved` 且无阶段决定。整组正向结论后仍需另走两阶段。对同号和改号组同时命中的目录，缺少任一项都不能通过。

```python
row = record_adjudication(review.pk, case_key=group.key, outcome="independent",
                          actor=engineer, reason="对象不同", reference="E1")
self.assertEqual(row.sources, {"before": [a1.pk, a2.pk], "after": [b1.pk, b2.pk]})
self.assertFalse(review.decisions.exists())
self.assertIsNone(approved_evidence(review.version_id))
```

`test_confirmed_pair_rejects` 指出 A2 对 B1，断言本轮工程驳回、业务不可写、原版本重送报 `correction_required`。`test_manual_conflict` 覆盖改号兼改描述、同号未改描述却确认异义、过期历史行、越组、伪造、跨版与人工正向。确认新文件可重新送审。`test_negative_rollback` 注入终态更新失败，负向裁定和驳回均不落库。

`test_invalid_and_stale_findings` 分别传空白理由、空白证据、未保存账号、重复或过期事项、错误配对、已写工程决定和已终结轮次，断言裁定、决定和状态均不变。`test_same_id_reused` 验证同号复用无需组内配对即可驳回，不能再次送审。`test_fresh_after_rejection`、`test_business_rechecks_sources`、`test_frozen_evidence_after_later_approval` 和 `test_append_only` 分别断言旧裁定失效、损坏拦截、旧凭证稳定及公开写删失败。

- [x] **2. 验证失败。** `"$PY" -B manage.py test apps.maintenance.tests.test_catalog_adjudication --settings=config.test_settings -v 2`，预期缺少裁定服务。
- [x] **3. 实现追加。** 同一锁序，验证最新待审轮、当前基准、无工程决定、保存账号及非空理由和引用。允许 `same_id → same_task/reused`、`renumber → independent/renumbered`、`manual → reused/renumbered`。系统同号两行已确定，正向结论或系统同号不传配对。组内改号至少一对且不重复，人工只传一对有效历史行和本版行，规范键关系须符合结论，已列事项禁止绕道。人工标识用相同摘要规则，原因用空元组。拒绝非法类型、重复、错轮、过期、越界及终态写入。
- [x] **4. 实现拦截。** 负向追加同时写工程驳回，禁止原版本再次送审。正向不自动决定。两次通过及读取证据均复核完整事项、来源、结论、理由和引用。旧版双证据规则保持，损坏返回 `None`。在 `catalog_history.py` 按批准顺序逐版核对冻结边界与历史裁定，避免递归查询。`catalog_adjudication.py` 负责追加，调用 `catalog_reviews.py` 的事务内驳回函数，禁止反向导入。普通驳回重送不继承裁定。
- [x] **5. 验证通过。** 重跑第 2 步与 T2 第 5 步。确保裁定、审批、历史读取及回滚断言均通过。
- [x] **6. 提交。** 仅提交 T3 文件，提交信息 `Record engineering findings and block unresolved catalog identities`。

### Task 4 · 并发验收与交接

**Files**　新增 `tests/test_catalog_adjudication_races.py`。若并发测试暴露问题，修正 T2、T3 对应服务。更新仓库根目录的 `STATUS.md`、`CONTEXT.md`、`docs/data-dictionary/2026-12-03-current-model-baseline.md`、[任务清单](2026-11-30-equipment-maintenance-backlog.md)和本计划。

**Interfaces**　复用 T2、T3 服务和 `race(first, second)`，采用 PostgreSQL 专用 `TransactionTestCase`。不增加业务接口。

- [x] **1. 编写并发验收。** `test_first_approval_race` 令两版在无历史时送审并完成工程复核，然后同时作业务通过。

```python
self.assertCountEqual(race(approve_first, approve_second), ["approved", "baseline_changed"])
self.assertEqual(CatalogReview.objects.filter(status="approved").count(), 1)
```

`test_opposite_findings` 断言同一事项只留一条，状态与胜者一致。`test_finding_vs_engineering` 断言只有正向记录先提交才可能通过，否则仍可重试。使用现有 5 秒锁等待和 10 秒语句超时。

- [x] **2. 执行隔离并发与全量检查。** 按[第二阶段 T3 第 5 步](2026-12-17-checklist-catalog-review-history.md)新建临时私有套接字 PostgreSQL，先核实目录、禁用 TCP、空库和连接。使用该步骤环境运行 `"$PY" -B manage.py test apps.maintenance.tests --settings=config.settings -v 2` 和 `"$PY" -B manage.py test --settings=config.settings -v 1`。确认新增并发用例真实执行。失败先复现再修正。无论成败都要关停并核实进程退出。
- [x] **3. 复跑 SQLite 和项目检查。**

```sh
"$PY" -B manage.py test apps.maintenance.tests apps.common.tests.test_workbooks --settings=config.test_settings -v 1
"$PY" -B manage.py test --settings=config.test_settings -v 1
"$PY" -B manage.py check --settings=config.test_settings
"$PY" -B manage.py makemigrations --check --dry-run --settings=config.test_settings
./scripts/codex-check
git diff --check
```

预期两端零失败，跳过仅限另一后端，系统零问题，迁移无漂移。与基线两端 422 项核对增量。字典说明旧轮规则、受保护引用、记录约束和内部服务边界。

- [x] **4. 记录并提交。** 在本计划和状态写明实际通过数、跳过及保留风险。再次运行项目检查，核对暂存路径，提交 `Verify catalog approval races and document adjudication history`。对 `f375469..HEAD` 做独立整分支审查，修复后重跑受影响检查，保留分支待用户选择集成方式。

## 本地验证记录 · 2026-12-17

- T1 先复现重复来源坐标未报错及缺少按历史追溯的服务，修复后 4 项新测试与第三阶段 9 项全部通过。T2 先验证旧基准可被错误通过、损坏批准可被忽略等问题，修复后 5 项全部通过。
- T3 在实现前验证裁定服务缺失、历史边界丢失仍能取证、空白工程引用仍能获批。15 项裁定测试通过。T4 新增 3 项 PostgreSQL 并发测试，专项和全量通过后又连续复跑三次，均零失败。
- 基线 422 项，含独立复核后的 3 项回归共增加 30 项。SQLite 专项 86 项通过、7 项跳过，全量 437 项通过、15 项跳过。临时 PostgreSQL 16.15 维护专项 86 项通过，全量 451 项通过、1 项跳过。均为另一数据库专用跳过。Django 无系统问题或迁移漂移。
- 在临时 PostgreSQL 从 0002 升级 0003，两条合成旧轮次均未回填规则或裁定。原批准可读，旧待审不可通过，驳回重送启用新规则。实例已关停。未访问真实目录或业务库。
- 独立复核后复现并修复早期旧规则业务决定损坏时的历史漏项。按决定主键界定范围，再核对状态和证据。旧规则中缺少业务决定的已批准轮次也须拦截。后续轮次损坏不改变早期完整凭证。复现非整数轮次被截断后误读问题，统一读写编号校验。两端全量复跑均零失败。
