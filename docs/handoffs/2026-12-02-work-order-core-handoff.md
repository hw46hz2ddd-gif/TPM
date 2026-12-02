# TPM 工单核心交接说明

更新日期：2026-12-02

交接范围：通用工单状态机与维修详情验收守卫完成后的项目状态

## 接手入口

1. 阅读仓库根目录 `AGENTS.md`、`CONTEXT.md` 和 `STATUS.md`。
2. 查看 GitHub PR #1：`https://github.com/hw46hz2ddd-gif/TPM/pull/1`。
3. 当前工作分支为 `codex/work-order-core`，远端已同步；本交接文档提交后以该分支最新提交为准。
4. 下一实施切片必须先完成设计与验收条件，再按 TDD 推进。

## 已完成范围

- 通用 `WorkOrder` 支持维护、维修、整改三种类型及待处理、处理中、待验收、已关闭、已撤销五种状态。
- 状态流转由事务服务统一执行，包含行锁、必填 `state_version` 乐观并发检查、必填退回/撤销原因、执行完成与工段长验收分离，以及追加式状态事件。
- 维修工单拥有一对一 `RepairDetails`，包含故障发生/发现时间、生产停机、维修处置、处理结果、原因状态和设备恢复状态。
- `details_version` 防止维修详情并发覆盖；服务拒绝纯空白文本、无时区时间、非法时间/原因组合和过期版本，失败时不产生部分写入。
- 维修工单提交待验收前必须完整；未恢复设备可以提交复核但不能关闭；设备恢复后允许在原因待分析状态下关闭，并暴露后续原因分析需求。
- 迁移 `workorders.0003_repairdetails` 会为既有维修工单补建空白详情。

## 关键实现位置

- `apps/workorders/models.py`：工单、状态事件与维修详情模型及数据库约束。
- `apps/workorders/services/transitions.py`：创建和状态流转服务、维修提交/关闭守卫。
- `apps/workorders/services/repairs.py`：维修详情更新服务。
- `apps/workorders/tests/`：模型、迁移、详情和状态流转回归测试。
- `docs/superpowers/specs/2026-12-01-work-order-core-design.md`：通用工单核心设计。
- `docs/superpowers/specs/2026-12-02-repair-work-order-details-design.md`：维修详情设计。
- `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`：跨模块待办清单。

## 验证基线

- SQLite 全量套件：101/101 通过。
- PostgreSQL 16.15 生产设置套件：101/101 通过，迁移执行至 `workorders.0003_repairdetails`。
- `DEBUG=true uv run python manage.py check`：通过。
- `DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings`：无迁移漂移。
- `git diff --check 58f310fb4569ce695c91b4b66fd4601ebd3d58fc..716379cd44ac5c7852b77647168c33bfdf7e8d99`：通过。
- `./scripts/codex-check`：通过。

## 下一项有界任务

设计并实现 Task 18 的下一切片：故障分类和排除元数据。范围包括：

- 操作人员提交的来源、报告者、现象和时间事实。
- 维护人员分配最终事件类型：有效故障或点检整改。
- 重复报修必须关联主工单。
- 误报/撤销排除原因使用已批准枚举；“其他”必须填写说明。
- 工段长关闭前复核分类、关联和必填字段。
- 保持有效故障、点检整改和撤销/误报的统计口径分离。

该切片不包含角色授权、通知、页面/API、MES、原因分析后续事项、正式工厂日历或生产身份/部署参数。

## 仍待外部输入

- 70 台候选设备的规范字段、22 组重复编号冲突处理、个人责任人、关键度和逐设备计划/清单适用范围。
- 工厂正式工作日历，包括周末班次、节假日和调休日。
- 生产身份、角色映射、运行时兼容性、包源、TLS/反向代理、上传与附件限制、备份恢复参数。
- MES 接口、设备映射、计数和数据质量规则仍按用户要求延后，不得推断。

## 接手约束

- 保持单工厂、本地部署的响应式 Web/PWA 边界；不扩展为原生移动端、多工厂、备件库存、预测性维护或云依赖核心流程。
- 产品行为使用 TDD：先见到失败测试，再做最小实现并运行相关套件。
- 保持故障与点检整改、执行完成与工段长验收、故障发生时间与生产停机时间之间的既有区分。
- 不硬编码尚未批准的身份、风险、日历、通知、备份或 MES 参数。
- 远端连接现已可推送；当前 PR 保持开放，合并需单独决策。

## 推荐恢复命令

```bash
git status --short --branch
git log --oneline --decorate -15
DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 1
./scripts/codex-check
```

完成下一切片时更新 `STATUS.md`，并在声称完成前报告精确测试结果、剩余风险和下一步。
