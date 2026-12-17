# Task 12 · 目录版本与审批历史 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在隔离测试库保存通过静态预检的目录，能从任一轮送审追到原始版本、两方决定和驳回理由，重复登记或并发提交不改写历史。

**Architecture:** 复用 PR #14 的同源预检，版本和条目一起写入。每个版本独立编号送审，决定只追加。仅从指定版本最新一轮的完整通过记录构造既有 `ReviewEvidence`，供只读校验使用。

**Tech Stack:** 沿用项目现有 Python 3.12、Django 5.2、openpyxl、内存 SQLite 和隔离 PostgreSQL，不新增依赖或指定生产版本。

**Spec:** [已批准设计](../specs/2026-12-17-maintenance-template-asset-plan-design.md) §3.1、§3.2 决定记录、§3.3 第 1 和 5 条、§8 A01/A02，衔接[首步](2026-12-17-checklist-template-validation.md)。用户已批准本计划及先工程后业务的顺序，基线为 `main@ff63eb6`。

## Global Constraints

- 只用合成 XLSX、测试账号和一次性数据库。不得读真实工作簿、`MD_Maintenance`、业务库或写入 279 项候选数据。只保存来源引用、摘要和规范化条目，不存文件内容。
- 仅接收 `Checklist - Daily`、`Checklist - Weekly`、`Checklist - Monthly`、`Checklist - Other` 的整本有效 `items`。预检、SHA-256 和条目必须来自同一份不可变字节。解析规则版本由服务端提供。
- 版本内 Task ID 以 `strip().casefold()` 唯一。保留显示值、前导零、来源页和行号、中文描述、行内责任和频次。不同版本之间不复制决定、不继承历史、不根据文字猜测是否同一任务。编号复用和改号仍由工程师核对。
- 人员外键使用 `settings.AUTH_USER_MODEL`，引用均为 `PROTECT`，时间由服务器按时区记录。只测试记录关系，不推定真实权限、两人是否必须不同或凭证真实性。Task 5、7、8 未满足前不开放正式审批入口。
- 不增加管理页面、命令、API、模板持久化、逐设备配置、调度、工单或 MES。保持 `validate_template` 的签名和零 SQL 行为。A02 的跨版本编号语义复核另行验收。

## Review Focus

1. T1　其他页仍有合法条目时，一张表含公式、缺失或出现 Unicode 重号，整个请求不得写入。
2. T1　同字节改名重试或两个连接同时首建，只生成一个完整版本，保留首个来源和创建人。改字节或解析规则须另建。
3. T2　两个送审请求同时到达，或旧请求在驳回后迟到，不能多开一轮或覆盖原轮。
4. T2　两方的决定分属不同轮次、不同内容或不同规则时不能组合。驳回后只补证，原理由仍可查。
5. T2、T3　两个相反决定只能保存一个。写决定后发生故障须回滚，残缺记录不能拼成双通过凭证。

---

## 已确认的处理顺序

先工程复核，再业务批准。任一步驳回即结束本轮，补证后两步都重做。两方必须在同一轮通过。本次仅支持首次送审和驳回后重送，通过后无重开入口。任一新文件或新解析规则从第 1 轮开始。

| 版本与送审 | 输入 | 预期结果 |
| --- | --- | --- |
| V1 第 1 轮 | 工程通过，业务驳回，理由为缺依据 | 两条决定永久保留，不能用于选项 |
| V1 第 2 轮 | 原文件补证，直接提交业务决定 | 拒绝。第 1 轮工程通过不计入本轮 |
| V1 第 2 轮 | 工程、业务依次通过 | 只返回绑定 V1 第 2 轮的两份模拟凭证 |
| V2 尚未送审 | 只改一行描述，沿用 V1 的任务编号 | 无凭证。旧版记录仍可按 V1 查询 |

## 执行约定

在包含已批准设计与本计划的干净开发分支执行。每个测试先验证失败，再只实现对应行为。使用 zsh 和现有虚拟环境。若独立检出目录没有 `.venv`，将下方 `PY` 改为原工作区虚拟环境解释器的绝对路径。以下命令均从仓库根目录运行。

```sh
PY="$PWD/.venv/bin/python"
export DEBUG=true
"$PY" -B manage.py test apps.maintenance.tests apps.common.tests.test_workbooks --settings=config.test_settings -v 1
```

首次预期 30 项全过。下文 `test`、`check`、`makemigrations` 均用上面的解释器。并发测试在对应任务内编写，用 T3 的隔离 PostgreSQL 命令运行。使用 `TransactionTestCase`、两个独立连接、带超时的同步屏障和有限等待，在事务外同步起跑，线程结束时关闭各自连接。SQLite 跳过只在 PostgreSQL 成立的断言。

### Task 1 · 原子登记不可变版本

**Files**

- 修改 `apps/maintenance/checklist_catalog.py`、`apps/maintenance/template_validation.py` 和 `apps/maintenance/tests/test_template_validation.py`，共享规范键、预检入口与合成数据。
- 新建 `apps/maintenance/apps.py`、`apps/maintenance/models.py`、`apps/maintenance/catalog_versions.py`、`apps/maintenance/migrations/__init__.py`、`apps/maintenance/migrations/0001_initial.py`。在 `config/settings.py` 注册 `apps.maintenance.apps.MaintenanceConfig`。
- 新建 `apps/maintenance/tests/catalog_fixtures.py`、`apps/maintenance/tests/test_catalog_versions.py`。同步 `docs/data-dictionary/2026-12-03-current-model-baseline.md`。

**Interfaces**

- `checklist_catalog.task_key(task_id: str) -> str`。将原 `_read_catalog` 和 `_CatalogSource` 公开为 `template_validation.read_catalog(data: bytes, *, filename: str) -> CatalogSource | ValidationFailure` 和 `CatalogSource`。原有测试同步改名。
- `catalog_versions.register_catalog(data: bytes, *, filename: str, source_ref: str, actor: AbstractBaseUser) -> CatalogVersion | ValidationFailure`。无效文件沿用预检诊断。空白来源或未保存账号抛 `ValidationError`。成功返回数据库中的原版本或新版本。

- [x] **1. 写入登记和失败测试。** 沿用现有 `catalog_bytes`，原样移入共享夹具。设 `data = catalog_bytes()`，在测试中用已保存账号调用登记函数。另测不同账号改名重试、解析常量替换、条目写入故障及第二个连接同时首建。

```python
# test_invalid_catalog_never_queries
with self.assertNumQueries(0):
    for bad in (catalog_bytes(description="=1"), catalog_bytes(omit_other=True),
                catalog_bytes(daily_id=" STRASSE ")):
        self.assertIsInstance(register_catalog(bad, filename="a.xlsx", source_ref="S1", actor=user), ValidationFailure)

# test_retry_preserves_first_source
v1 = register_catalog(data, filename="a.xlsx", source_ref="S1", actor=user)
retry = register_catalog(data, filename="b.xlsx", source_ref="S2", actor=other)
self.assertEqual((retry.pk, retry.source_ref, retry.created_by_id), (v1.pk, "S1", user.pk))
self.assertEqual((v1.sha256, v1.parser_version), (sha256(data).hexdigest(), "checklist-catalog-v1"))
self.assertEqual(set(v1.items.values_list("task_key", flat=True)), {"001", "strasse", "m-1", "o-1"})
self.assertEqual(v1.items.get(task_key="strasse").task_id, "Straße")
```

断言 `test_changed_bytes_or_parser` 的三种输入有三个不同 UUID。`test_existing_catalog_mismatch` 模拟已有条目不完整，断言返回 `catalog_conflict` 且没有补写。`test_source_row_roundtrip` 将按工作表和源行号配对的六项原始字段与预检输出逐项比较。断言 `test_item_failure_rolls_back_version` 两表均为 0 行。断言 `test_concurrent_registration` 两个返回 UUID 相同且只有 1 个版本、4 行。另测已保存对象的 `save/delete`、批量更新删除、冲突覆盖和补插第 5 行均被拒绝。

- [x] **2. 验证红灯。** 运行 `"$PY" -B manage.py test apps.maintenance.tests.test_catalog_versions --settings=config.test_settings -v 2`，首次应缺少登记入口或模型。
- [x] **3. 提取共享读取。** 预检重号、模板选择、持久化共用 `task_key`。保持 `PARSER_VERSION = "checklist-catalog-v1"` 与 `ValidationFailure.issues` 顺序。不得使纯校验模块导入 ORM。
- [x] **4. 注册应用并建立两表。** `CatalogVersion(id UUID, sha256, parser_version, source_ref, created_by, created_at)` 对摘要和规则建立联合唯一。反向名 `items` 的 `CatalogItem(version, task_id, task_key, description_cn, responsible, cadence, sheet_name, source_row_number)` 对版本和规范键联合唯一，行号大于零，角色及频次沿用已有枚举值。参考 `apps/assets/models.py` 实例和 QuerySet 保护，公开 ORM 禁止改删、覆盖和事后扩充，初始条目仅由登记事务内部插入。此保护不覆盖特权 SQL。
- [x] **5. 实现登记。** 先预检再开 `transaction.atomic()`。按摘要和规则 `get_or_create`，只有新建时写全量条目。由数据库唯一键处理首次竞争，已有版本按字段核对完整条目，遇不一致抛 `ValidationError(code="catalog_conflict")`，禁止修补或吞掉其他异常。
- [x] **6. 生成并验证迁移。** 运行 `"$PY" -B manage.py makemigrations maintenance --settings=config.test_settings`，检查仅生成 0001。重跑第 2 步、30 项原测试和 T3 的 PostgreSQL 专项，预期零失败。字典列出唯一键和来源。
- [x] **7. 单独提交。** 检查以下路径仅有本任务差异。

```sh
git add -- config/settings.py apps/maintenance/{apps,models,catalog_versions,checklist_catalog,template_validation}.py apps/maintenance/migrations/{__init__,0001_initial}.py apps/maintenance/tests/{catalog_fixtures,test_catalog_versions,test_template_validation}.py docs/data-dictionary/2026-12-03-current-model-baseline.md
git diff --cached --check
git commit -m "Register immutable checklist catalog versions atomically"
```

### Task 2 · 送审、驳回与补证重送

**Files**

- 修改 `apps/maintenance/models.py` 和 `docs/data-dictionary/2026-12-03-current-model-baseline.md`。
- 新建 `apps/maintenance/catalog_reviews.py`、`apps/maintenance/migrations/0002_catalog_reviews.py`、`apps/maintenance/tests/test_catalog_reviews.py`。

**Interfaces**

- 接收 T1 的 `CatalogVersion.id`，使用既有 `CatalogIdentity(sha256, parser_version)`、`ReviewEvidence(stage, identity, round_no, passed, reference)`。
- `start_review(version_id: UUID, *, expected_last_round: int, actor: AbstractBaseUser, reference: str) -> CatalogReview`。首次传 0，重送传上次驳回轮号。
- `record_decision(version_id: UUID, *, evidence: ReviewEvidence, actor: AbstractBaseUser, reason: str) -> CatalogDecision`。只接收 `engineering` 或 `business`、真正的布尔值、正整数轮号、非空依据和理由。无效输入用 `ValidationError`，陈旧或已终结用 `review_conflict`，身份不符用 `identity_mismatch`，顺序错误用 `stage_conflict`。

- [x] **1. 写失败测试。** 用 T1 固定版本 `v1`、对应 `key` 及已保存的送审人、工程和业务测试账号。

```python
# test_resubmit_requires_fresh_engineering
first = start_review(v1.pk, expected_last_round=0, actor=author, reference="S1")
eng = ReviewEvidence("engineering", key, 1, True, "E1")
biz = ReviewEvidence("business", key, 1, False, "B1")
record_decision(v1.pk, evidence=eng, actor=engineer, reason="已核对")
record_decision(v1.pk, evidence=biz, actor=reviewer, reason="缺依据")
second = start_review(v1.pk, expected_last_round=1, actor=author, reference="S2")
first.refresh_from_db()
self.assertEqual((first.status, second.round_no, second.status), ("rejected", 2, "pending"))
self.assertEqual(first.decisions.get(stage="business").reason, "缺依据")
with self.assertRaises(ValidationError) as error:
    record_decision(v1.pk, evidence=replace(biz, round_no=2, passed=True, reference="B2"),
                    actor=reviewer, reason="收到补证")
self.assertEqual(error.exception.code, "stage_conflict")
self.assertFalse(second.decisions.exists())
```

`test_invalid_evidence` 依次换摘要、规则、旧轮号、`True` 轮号、数字 1 作为通过值、空白引用或理由，断言记录数不变。`test_rejected_or_approved_is_final` 覆盖工程驳回、业务驳回和双通过，禁止再写该轮，已通过禁止重送。`test_double_submission` 两连接争抢同一轮，断言仅 1 次成功、1 个 `review_conflict`、1 轮待审。另绕过服务在隔离测试事务检查数据库拒绝第二轮同时待审。

`test_stale_submission` 在第 1 轮驳回后重放初次请求，断言 `review_conflict` 且仍只有 1 轮。`test_competing_business_decisions` 两连接对同轮提交相反决定，断言恰有 1 条业务决定、1 个冲突，状态与胜者一致。`test_transition_failure_rolls_back` 注入终结更新异常，重读只剩工程决定且仍待审。

- [x] **2. 验证红灯。** 运行 `"$PY" -B manage.py test apps.maintenance.tests.test_catalog_reviews --settings=config.test_settings -v 2`，首次应缺少送审服务。
- [x] **3. 建表并生成迁移。** `CatalogReview(version, round_no, submitted_by, submitted_at, reference, status)` 设版本内轮号唯一、轮号大于 0、状态限 `pending/approved/rejected`，条件唯一约束限制同版本至多一轮 `pending`。`CatalogDecision(review, stage, passed, actor, decided_at, reference, reason)` 的反向名为 `decisions`，同轮阶段唯一，阶段有数据库约束。两表沿用 T1 写保护，轮次仅服务内允许一次从待审到终态的条件更新。运行 `"$PY" -B manage.py makemigrations maintenance --name catalog_reviews --settings=config.test_settings`，预期仅新增 0002。
- [x] **4. 实现两个写入口。** 事务内先 `select_for_update()` 锁版本，再按轮号倒序取最新轮核对前置条件。比对送审时的预期轮次，禁止布尔或负数。决定必须绑定锁内版本的摘要、解析规则及当前轮号。首步工程通过保持待审，业务通过才为通过，任一步驳回即终结。写决定和推进状态同一事务提交，受影响行数异常则回滚。
- [x] **5. 重跑第 2 步和 T3 的 PostgreSQL 专项。** 确认三种终结路径、重复与陈旧请求、竞态和数据库条件唯一约束通过。字典补充轮次、状态和决定追溯方式。
- [x] **6. 单独提交。**

```sh
git add -- apps/maintenance/{models,catalog_reviews}.py apps/maintenance/migrations/0002_catalog_reviews.py apps/maintenance/tests/test_catalog_reviews.py docs/data-dictionary/2026-12-03-current-model-baseline.md
git diff --cached --check
git commit -m "Track checklist review rounds and append-only decisions"
```

### Task 3 · 同轮凭证读取与端到端回归

**Files**

- 修改 `apps/maintenance/catalog_reviews.py` 和 `apps/maintenance/tests/test_catalog_reviews.py`，新建 `apps/maintenance/tests/test_catalog_review_integration.py`。更新 `STATUS.md` 和本计划执行记录。

**Interfaces**

- `approved_evidence(version_id: UUID) -> tuple[ReviewEvidence, ReviewEvidence] | None`。版本不存在、最新轮未通过或证据不全时返回 `None`。只按工程、业务顺序一次性返回完整一对。该结果只描述指定历史版本，不授予正式选用权。

- [x] **1. 写集成和故障测试。** 在独立测试的 setUp 中用 T2 入口重建第二轮待审状态，不依赖测试执行顺序。

```python
# test_only_current_pair_validates_the_exact_workbook
self.assertIsNone(approved_evidence(v1.pk))
e2 = ReviewEvidence("engineering", key, 2, True, "E2")
b2 = ReviewEvidence("business", key, 2, True, "B2")
record_decision(v1.pk, evidence=e2, actor=engineer, reason="复核补证")
self.assertIsNone(approved_evidence(v1.pk))
record_decision(v1.pk, evidence=b2, actor=reviewer, reason="同意")
pair = approved_evidence(v1.pk)
self.assertEqual(pair, (e2, b2))
args = dict(filename="a.xlsx", engineering=pair[0], business=pair[1],
            references=(TemplateReference(key, "001"),))
with self.assertNumQueries(0):
    self.assertIsInstance(validate_template(data, **args), TemplateSelection)
    self.assertIsInstance(validate_template(catalog_bytes(description="复查"), **args), ValidationFailure)
```

`test_incomplete_history_returns_none` 以隔离夹具模拟缺一方、空引用或存在驳回决定的异常通过记录，均无凭证。`test_history_protection` 验证删除关联人员被保护，旧理由、身份和时间无法通过实例或批量操作改写。

- [x] **2. 验证红灯。** 运行 `"$PY" -B manage.py test apps.maintenance.tests.test_catalog_review_integration --settings=config.test_settings -v 2`，预期缺少读取入口。
- [x] **3. 实现读取。** 先取该版本最新轮，再判断状态，禁止先筛通过轮。检查两阶段唯一、齐全、通过、引用和理由非空。身份和轮号从对应版本和轮次派生。禁止从不同轮次各取一条、信任调用者传入的批准标志或改变纯校验入口。
- [x] **4. 完成 SQLite 回归和迁移检查。**

```sh
"$PY" -B manage.py test apps.maintenance.tests apps.common.tests.test_workbooks --settings=config.test_settings -v 1
"$PY" -B manage.py test --settings=config.test_settings -v 1
"$PY" -B manage.py check --settings=config.test_settings
"$PY" -B manage.py makemigrations --check --dry-run --settings=config.test_settings
```

预期零失败，单列数据库专用跳过项，系统检查零问题，迁移检查 `No changes detected`。

- [x] **5. 验证 PostgreSQL。** 先以 `initdb` 在临时目录初始化独立集群，只开启私有 Unix socket。用 `pg_ctl` 启动并通过 `psql` 核对数据目录、禁用 TCP、当前连接为本地 socket。创建空库 `tpm_test`，确认 `PG_TMP` 为本次临时 socket 绝对目录，`PG_TEST_PORT` 为本次端口。未核实前停止，不回退默认连接。每次检查后即使失败也单独关闭临时集群并核对进程退出。

```sh
(
  export DEBUG=false SECRET_KEY=test-only-secret ALLOWED_HOSTS=testserver,example.test
  export ASSET_PUBLIC_ORIGIN=https://example.test TPM_ENVIRONMENT_ID=test
  export DB_USER=tpm_test DB_NAME=tpm_test DB_PASSWORD=test
  export DB_HOST="${PG_TMP:?}" DB_PORT="${PG_TEST_PORT:?}"
  "$PY" -B manage.py test apps.maintenance.tests --settings=config.settings -v 2 &&
  "$PY" -B manage.py test --settings=config.settings -v 1
)
```

必须看到并发首建、并发送审、相反决定和部分唯一约束测试实际通过。单列仅限 SQLite 的跳过项。保留基线差异说明，不用上次结果替代。

- [x] **6. 记录与提交。** 在状态和本计划写明真实通过数、跳过原因、遗留事项、未开放的入口。运行以下检查并核对暂存清单仅含本任务文件。

```sh
./scripts/codex-check
git diff HEAD --check
git add -- apps/maintenance/catalog_reviews.py apps/maintenance/tests/{test_catalog_reviews,test_catalog_review_integration}.py STATUS.md docs/superpowers/plans/2026-12-17-checklist-catalog-review-history.md
git diff --cached --check
git status --short
git commit -m "Read matched checklist evidence from one completed review round"
```

交付本地提交与验证记录，保留真实目录、跨版本编号复核和设备适用性待办。未获新指示不推送。

## 本地执行结果 · 2026-12-17

- 文档基线 `64a61ee`。原子登记 `571bd63`。轮次及决定 `c228815`。读取只返回同轮齐全的两份凭证，未通过、证据残缺或只在旧轮通过时均无结果。
- 在 `ff63eb6` 的 389 项基础上新增 24 项测试。SQLite 专项 50 项通过、4 项跳过，全量 401 项通过、12 项跳过。临时 PostgreSQL 16.15 维护专项 47 项全部通过，全量 412 项通过、1 项跳过。跳过项均属另一后端。系统检查无问题，迁移无漂移，临时集群已关闭并清理。
- 为封闭公开 ORM 写入，登记时用事务保存点、唯一约束和内部写入接口完成首次创建与冲突重读。未对业务库运行迁移，未读取或批准真实目录。下一步单独处理跨版本任务编号复核。
- 整分支审查后补测两处。条件更新成功时同步返回对象的终态。并发测试的工作连接限制锁等待 5 秒、语句执行 10 秒，生产连接不变。
- 暂留一项边界。独立 PostgreSQL 实验中，6400 字符的难压缩合成 Task ID 通过预检，索引项 6432 字节超过测试库 2704 字节的限制。登记事务回滚后版本与条目均为 0 行。正式入口开放前应提供源行诊断，暂未设置业务编号长度上限。
