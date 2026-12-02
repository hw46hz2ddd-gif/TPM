# TPM 工单分类与排除元数据交接说明

更新日期：2026-12-02

交接范围：Task 18C“故障分类与排除元数据”已实现、独立审查、验证并推送后的项目状态。

## 接手入口

1. 阅读仓库根目录 `AGENTS.md`、`CONTEXT.md`、`STATUS.md`，再阅读本文件。
2. 当前工作分支为 `codex/work-order-core`，本地与 `origin/codex/work-order-core` 同步于 `ae1e71a44f56ac7e04807ab82ad08c072c61c7ea`。
3. GitHub PR #1 仍开放，目标分支为 `main`：`https://github.com/hw46hz2ddd-gif/TPM/pull/1`。
4. 远端 PR 的头提交已经是 `ae1e71a`；GitHub 集成没有修改 PR 标题/正文的权限，因此其文字说明仍停留在 18B/101 项测试，不能据此判断实际交付范围。

## 已完成范围

- 新增一对一 `WorkOrderClassification`，仅适用于维修和整改工单；计划维护工单不创建分类记录。
- 报告来源、报告者、报告时间和现象，与维护人员给出的最终事件分类分开保存；分类记录拥有独立乐观并发令牌 `classification_version`。
- 最终分类区分 `valid_failure`、`inspection_rectification` 和 `excluded`。有效故障仅限维修工单；点检整改可用于整改工单和未停产维修工单，已停产维修不能被分类为点检整改。
- 排除项使用已批准的结构化原因。重复报修必须直接链接同设备、报告完整、非排除且非重复链的主工单；链接受 `PROTECT` 保护。
- 分类编辑、维修详情编辑和状态流转使用固定锁顺序：`WorkOrder` → `RepairDetails`（适用时）→ `WorkOrderClassification`。任一状态、详情或分类版本过期都会拒绝写入。
- 维修/整改工单提交待验收和关闭前需具有完整的非排除分类；排除项只能通过撤销终止，且仍要求单独的撤销操作说明。
- 迁移 `workorders.0004_workorderclassification` 为既有维修/整改工单创建空白分类记录，包括历史终态记录；回填可重放，会保留已有分类的事实和版本，并补建缺失行。

## 关键实现位置

- `apps/workorders/models.py`：`WorkOrderClassification`、枚举、关系和数据库约束。
- `apps/workorders/migrations/0004_workorderclassification.py`：表结构和可重放数据回填。
- `apps/workorders/services/classifications.py`：分类更新、字段规范化、重复主工单和转移守卫校验。
- `apps/workorders/services/repairs.py`：与分类一致的维修详情反向守卫。
- `apps/workorders/services/transitions.py`：提交、撤销和关闭时的分类版本/完整性守卫。
- `apps/workorders/tests/test_models.py`、`test_migrations.py`、`test_classifications.py`、`test_repairs.py`、`test_transitions.py`：模型、迁移、服务和状态机覆盖。
- `docs/superpowers/specs/2026-12-02-work-order-classification-design.md`：已批准设计。
- `docs/superpowers/plans/2026-12-02-work-order-classification.md`：已完成实施计划。

## 提交与验证基线

本切片提交（按顺序）：

- `e859161 docs: plan work order classification`
- `4de7421 feat: add work order classification metadata`
- `80a3e2e feat: classify reactive work orders`
- `231c7b8 feat: guard classified work order transitions`
- `48aae81 docs: record work order classification delivery`
- `ae1e71a fix: make classification backfill replay-safe`

最终验证：

- SQLite 全量套件：160/160 通过。
- PostgreSQL 16.15 一次性生产设置套件：160/160 通过，迁移执行至 `workorders.0004_workorderclassification`。
- `DEBUG=true uv run python manage.py check`：通过。
- `DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings`：无迁移漂移。
- `git diff --check`：通过。
- `./scripts/codex-check`：通过。
- 独立最终审查：Critical 0、Important 0、Minor 0，结论可合并。

## 下一项有界任务

先取得任务 5 的厂内身份输入，再设计 Task 18 的角色授权切片：将真实账号映射到操作人员、维护人员、设备工程师和工段长，并明确/执行报告、分类、撤销、提交、退回和关闭的授权边界。

不得在 IT 确认身份提供方、目录字段、角色归属及审计要求之前猜测生产权限模型。

## 保持开放的范围和风险

- 角色授权、真实身份映射、通知、页面/API、点检来源外键、原因分析后续事项、正式工厂日历、MES、报表和生产部署参数均不属于 Task 18C。
- 服务层是受支持的业务写入口。直接 ORM 写入仅受同一行数据库约束保护，可能绕过跨记录业务规则。
- 后续并发加固可增加 PostgreSQL 双事务测试：一个请求将工单设为重复项，另一个请求将主工单设为排除项。当前两条路径均先锁定共享主工单，因此没有已知缺陷。
- 仍需厂方提供 70 台候选设备的规范字段、22 组重复编号的处理、个人责任人、关键度、逐设备维护计划/检查表、正式工作日历，以及 IT 身份/部署/安全/备份参数。

## 推荐恢复命令

```bash
git status --short --branch
git log --oneline --decorate -12
DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 1
./scripts/codex-check
```

开始任何下一切片前，先在 `STATUS.md` 与 backlog 中确认范围仍然成立；完成后更新两处文档，并报告精确验证结果、遗留风险和下一步。
