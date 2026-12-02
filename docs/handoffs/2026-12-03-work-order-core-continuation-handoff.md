# 工单核心项目续接交接

**日期：** 2026-12-03

**续接目标：** 保持 Task 19A 已发布基线稳定，优先取得 Task 5 身份输入；若外部输入仍未到达，只推进一个明确批准的、无阻塞的小切片。

## 从这里开始

1. 在仓库根目录先读 `AGENTS.md`、`CONTEXT.md` 和 `STATUS.md`。
2. 运行 `git status --short --branch`，确认 `codex/work-order-core` 跟踪 `origin/codex/work-order-core` 且工作树干净。
3. 读取 [Task 19A 功能交接](2026-12-02-failure-metrics-service-handoff.md)；统计口径、接口和验证证据以该文档为准。
4. 检查 [Task 5 身份输入确认表](2026-12-02-task-5-identity-input-request.md) 是否已有 IT/业务完整批准。输入未批准时，身份、角色授权和权限矩阵仍不可实现。
5. 若 Task 5 仍阻塞，在改代码前从 backlog 选择并批准一个独立切片；当前最小候选是 Task 7 的既有字段、状态与迁移兼容数据字典。

完成上述五步且下一切片目标、非目标和完成标准明确后，才进入新的设计或实现流程。

## Git 与 PR 状态

- 工作树：`/Users/louiswang/.codex/worktrees/work-order-core-1166/TPM`
- 分支：`codex/work-order-core`
- 远端：`origin/codex/work-order-core`
- PR：[hw46hz2ddd-gif/TPM#1](https://github.com/hw46hz2ddd-gif/TPM/pull/1)，目标分支 `main`，当前为 open、非 draft。
- Task 19A 功能提交：`d6a4842`；交付文档提交：`ccc4e30`；DST 重复小时修复：`119c810`；发布状态同步：`27db999`。
- 远端 `main` 为 `08906f6`，也是当前分支的 merge base；GitHub 连接器曾返回 `mergeable=false`，但远端 main 没有从该基点前移，未发现真实分叉冲突。
- PR head 已包含已发布提交。GitHub 连接器缺少更新 PR 元数据权限（HTTP 403），本机没有 `gh`，所以 PR 标题和正文仍是旧版本；不要把旧正文中的 101 项测试数字当成当前基线。
- GitHub 未返回该 head 的 Actions workflow run；当前没有 CI 结果可替代本地验证。

## 已完成基线

- Task 18A：通用工单状态机、版本控制和状态事件。
- Task 18B：维修详情、停机时间、处置/原因/恢复守卫和验收条件。
- Task 18C：报告事实、有效故障/点检整改/排除分类及重复关联。
- Task 5：只完成输入确认包，真实身份和授权尚未实现。
- Task 19A：完成内部只读故障统计服务；Task 19 整体仍未完成。

Task 19A 的设计、接口和非目标见：

- `docs/superpowers/specs/2026-12-02-failure-metrics-service-design.md`
- `docs/superpowers/plans/2026-12-02-failure-metrics-service.md`
- `docs/handoffs/2026-12-02-failure-metrics-service-handoff.md`

## 最新验证证据

- metrics 专项：11/11 通过。
- SQLite 全量：171/171 通过。
- Django system check：0 issues。
- 迁移漂移检查：`No changes detected`。
- `./scripts/codex-check`：PASS。
- `git diff --check`：PASS。

本切片未执行一次包含新增 metrics 查询的最新 PostgreSQL 回归；此前 PostgreSQL 16.15 验证覆盖 160 项旧基线。把这一点作为生产前验证缺口保留。

## 当前阻塞与边界

- **首要阻塞：** Task 5 的身份提供方、稳定目录标识、人员/角色/作用域映射、职责分离、生命周期和授权审计尚未获批。
- **Task 19 未完成：** 页面、API、导出、计划维护指标、点检整改指标、权限、生产数据、MES 和生产日历均未交付。
- **生产未就绪：** 正式 PostgreSQL、网络、TLS、备份、依赖来源和运维参数仍需 IT 验证。
- **已延后 Minor：** 非 `datetime` 周期端点返回 `AttributeError` 而非统一 `ValueError`；组合筛选测试尚缺故意不匹配的设备/产线交叉用例。
- **性能观察项：** 当前服务在 Python 中归一有效故障明细；在约 200 台设备范围内暂接受，正式看板出现代表性历史量和延迟目标后再决定下推查询。

## 下一步决策

优先路径：取得 Task 5 完整批准，然后为真实身份到操作人员、维护人员、设备工程师和工段长的映射编写独立设计与计划。

备用路径：Task 5 仍无输入时，先审阅 backlog 中 Task 7 数据字典候选，确认它不依赖未批准身份或生产参数，再单独规划。不要直接扩展 Task 19 看板/导出，也不要猜测工厂身份、日历、MES 或部署参数。

## 新切片交付要求

- 先定义目标、范围、非目标和完成标准。
- 产品行为按 TDD 执行并保留 RED→GREEN 证据。
- 更新 `STATUS.md` 与对应 handoff；状态/指导文档变化后运行 `./scripts/codex-check`。
- 完成前运行相关专项、全量测试、Django check、迁移漂移检查和 `git diff --check`。
- 推送、合并或创建外部资源前取得当前用户明确授权。
