# 工单核心项目续接交接

**日期：** 2026-12-03

**续接目标：** 保持 Task 19A 已发布基线稳定，优先取得 Task 5 身份输入；若外部输入仍未到达，只推进一个明确批准的、无阻塞的小切片。

## 从这里开始

1. 在仓库根目录先读 `AGENTS.md`、`CONTEXT.md` 和 `STATUS.md`。
2. 运行 `git status --short --branch`，确认 `codex/work-order-core` 跟踪 `origin/codex/work-order-core` 且工作树干净。
3. 读取 [Task 19A 功能交接](2026-12-02-failure-metrics-service-handoff.md)；统计口径、接口和验证证据以该文档为准。
4. 检查 [Task 5 身份输入确认表](2026-12-02-task-5-identity-input-request.md) 是否已有 IT/业务完整批准。输入未批准时，身份、角色授权和权限矩阵仍不可实现。
5. 若 Task 5 仍阻塞，在改代码前从 backlog 选择并批准一个独立切片；原 Task 7 既有字段、状态与迁移兼容数据字典候选已作为 Task 7A 交付，后续切片须重新选择和批准。

完成上述五步且下一切片目标、非目标和完成标准明确后，才进入新的设计或实现流程。

## Git 与 PR 状态

- 工作树：`/Users/louiswang/.codex/worktrees/work-order-core-1166/TPM`
- 分支：`codex/work-order-core`
- 远端：`origin/codex/work-order-core`
- PR：[hw46hz2ddd-gif/TPM#1](https://github.com/hw46hz2ddd-gif/TPM/pull/1)，目标分支 `main`，当前为 open、非 draft。
- Task 19A 功能提交：`d6a4842`；交付文档提交：`ccc4e30`；DST 重复小时修复：`119c810`；发布状态同步：`27db999`。
- Task 7A 设计提交：`45456cb`；执行计划：`5585cdc`；数据字典：`a99ea92`；状态同步：`8e88c39`；审阅修正：`4be7732`。
- 当前状态刷新：`d411a2e`；PostgreSQL 171 项回归记录：`1bff902`；组合筛选回归测试与 172 项基线：`d36ffa7`。
- 本地续接交接刷新提交为 `8e44e7c`；本次更新前本地 `codex/work-order-core` 比 `origin/codex/work-order-core` 领先 1 个提交。远端克隆仍只会取得 `d36ffa7` 及之前内容，除非后续经明确授权同步该提交或改用一个包含它的已提交本地来源。
- 远端 `main` 为 `08906f6`，也是当前分支的 merge base；GitHub 连接器曾返回 `mergeable=false`，但远端 main 没有从该基点前移，未发现真实分叉冲突。
- 已发布分支和 PR head 包含 `d36ffa7`。更新 PR 元数据仍因 GitHub 连接器权限不足返回 HTTP 403，本机没有 `gh`，所以 PR 标题和正文仍是旧版本；不要把旧正文中的 101 项测试数字当成当前基线。
- GitHub 未返回该 head 的 Actions workflow run；当前没有 CI 结果可替代本地验证。

## 已完成基线

- Task 18A：通用工单状态机、版本控制和状态事件。
- Task 18B：维修详情、停机时间、处置/原因/恢复守卫和验收条件。
- Task 18C：报告事实、有效故障/点检整改/排除分类及重复关联。
- Task 5：只完成输入确认包，真实身份和授权尚未实现。
- Task 7A：完成 [当前模型数据字典基线](../data-dictionary/2026-12-03-current-model-baseline.md)；只覆盖已实现模型，Task 7 整体仍为部分完成。
- Task 19A：完成内部只读故障统计服务；Task 19 整体仍未完成。

Task 19A 的设计、接口和非目标见：

- `docs/superpowers/specs/2026-12-02-failure-metrics-service-design.md`
- `docs/superpowers/plans/2026-12-02-failure-metrics-service.md`
- `docs/handoffs/2026-12-02-failure-metrics-service-handoff.md`

## 最新验证证据

- metrics 专项：12/12 通过。
- SQLite 全量：172/172 通过。
- Django system check：0 issues。
- 迁移漂移检查：`No changes detected`。
- `./scripts/codex-check`：PASS。
- `git diff --check`：PASS。

一次性 PostgreSQL 16.15 实例在 `127.0.0.1:55439` 应用全部迁移并以生产设置运行当前 172 项套件，172/172 通过，包含 12 项 failure metrics 测试；Django system check 为 0 issues。验证后服务器已停止，端口已释放，临时目录 `/private/tmp/tpm-filter-mismatch-pg.HP6ZPU` 已删除。该结果关闭本地 PostgreSQL 最新全量回归缺口，但不替代工厂生产版本与环境验收。

## 当前阻塞与边界

- **首要阻塞：** Task 5 的身份提供方、稳定目录标识、人员/角色/作用域映射、职责分离、生命周期和授权审计尚未获批。
- **Task 19 未完成：** 页面、API、导出、计划维护指标、点检整改指标、权限、生产数据、MES 和生产日历均未交付。
- **生产未就绪：** 正式 PostgreSQL、网络、TLS、备份、依赖来源和运维参数仍需 IT 验证。
- **已延后 Minor：** 非 `datetime` 周期端点返回 `AttributeError` 而非统一 `ValueError`。
- **性能观察项：** 当前服务在 Python 中归一有效故障明细；在约 200 台设备范围内暂接受，正式看板出现代表性历史量和延迟目标后再决定下推查询。

## 下一步决策

优先路径：取得 Task 5 完整批准，然后为真实身份到操作人员、维护人员、设备工程师和工段长的映射编写独立设计与计划。

备用路径：Task 5 仍无输入时，推荐把非 `datetime` 周期端点的 `AttributeError` 统一为约定的 `ValueError`，并以 TDD 补充回归测试；这是当前最小的无阻塞候选，但仍须取得用户明确批准。不要自动扩展 Task 7 后续模型或 Task 19 看板/导出，也不要猜测工厂身份、日历、MES 或部署参数。

## 长任务调度方案适配性

这里必须区分两个调度层：

- **项目开发调度：** 之前研究的 OpenAI Symphony 以 issue tracker 作为持久任务队列，轮询可执行 issue，为每项任务创建独立 Git 工作区，并在其中启动 Codex；它适合把已批准、边界明确、可独立验证的切片逐项派发。
- **产品运行调度：** 本项目已批准的应用架构是在同一 Django 代码库中提供独立周期任务进程，由厂内 IT 的既有任务调度机制定期调用；首期不增加 Redis/Celery。它服务于后续 MES 读取、维护计划触发、通知和到期提醒，不应由 Symphony 代替。

结论：**本项目适合在完成准备后对 Symphony 做单并发、人工准入和人工验收的受控试跑，但当前不适合让它无人值守地连续执行整个 backlog。**有利条件是仓库已有 Git remote、清晰的 `AGENTS.md`/`CONTEXT.md`/`STATUS.md`、有边界的 issue 模板、显式依赖和有限验证命令。当前缺口是本仓库尚无适配后的 `WORKFLOW.md`，tracker 及其读写权限未选定，本地权威分支领先远端 1 个提交，而且 Task 5、生产参数、正式日历和业务数据均依赖人工或外部责任方交付。调度器的重试不能解除这些阻塞，也不得把敏感身份资料写入 tracker。

若进入试跑，应继续保持单并发、每个 issue 独立克隆、`workspace-write` 和按需批准；推送、合并、部署、修改 remote 或创建外部资源仍须取得当前用户明确授权。首个候选可使用下面已列出的非 `datetime` 端点小切片，但只有在该切片本身和 Symphony 试跑均获得明确批准后才能执行。

## 待完成任务清单

当前共 17 项：已完成 5 项，待完成 12 项。以下复选框同时保留已完成轨迹和当前未完成事项；未完成项不代表已批准开始实现。每次只选择一个边界明确的小切片；进入代码工作前仍须确认该切片的目标、范围、非目标和完成标准。

### P0：解除首要外部阻塞

- [ ] 由 IT 与业务在厂内受控位置完整填写并批准 Task 5 身份输入确认表；所有必需项须为“已确认”或有理由的“不适用”，逐项能追溯到 I2 批准记录，并在 I3 完成整体批准。
- [ ] 取得可公开记录的脱敏受控填写件编号和批准状态后，仅把该状态同步到仓库；不得提交姓名、稳定账号标识、人员—角色—作用域映射或任何秘密材料。
- [ ] Task 5 批准后，为真实账号到操作人员、维护人员、设备工程师和工段长的映射，以及报告、分类、撤销、提交、退回和关闭授权，编写独立设计与实施计划；批准前不得实现或推定生产权限模型。

### P1：已完成的 Task 7A 候选切片

- [x] 对照 backlog 审阅 Task 7 的既有字段、状态/事件定义和迁移兼容数据字典候选，确认它不依赖未批准身份、生产参数、MES 或厂内日历。
- [x] 把 Task 7 候选收敛为一个可独立验收的小切片，明确目标、范围、非目标和完成标准，并在改代码前取得用户明确批准。
- [x] 交付 [Task 7A 当前模型数据字典基线](../data-dictionary/2026-12-03-current-model-baseline.md)；后续责任人、风险、计划、MES、点检、通知和通用审计模型不在本切片内，Task 7 整体仍为部分完成。

### P2：验证与已知质量缺口

- [x] 在一次性 PostgreSQL 16.15 环境对当前 172 项基线执行完整回归；172/172 通过，包含 12 项 metrics 测试，迁移与 system check 正常，临时服务器、端口和目录均已清理。
- [ ] 将非 `datetime` 周期端点当前抛出的 `AttributeError` 统一为约定的 `ValueError`，并补充回归测试；作为独立批准的小切片处理。
- [x] 增加设备与产线组合筛选故意不匹配的 metrics 用例，确认 attributed/unattributed 事件和汇总均为空；通过临时 mutation 验证该用例能捕获忽略第二个筛选条件的回归，生产服务无需修改。
- [ ] 在具备 GitHub PR 元数据更新权限或可用 `gh` 后，更新 PR #1 的标题和正文，使其反映 Task 19A、Task 7A 及 172 项当前基线；推送 Task 7A 后的最新尝试仍返回 HTTP 403，在此之前以本交接和 Task 19A 交接为准。

### P3：Symphony 项目执行调度准备

- [ ] 选择并批准 tracker、项目范围、可执行/人工复核/终态、依赖表达和最小权限凭据；当前仓库与 PR 位于 GitHub，GitHub Issues 是低摩擦候选，但现有 PR 元数据写入 HTTP 403 不能证明 issue 回写权限可用，须单独验证。Task 5 的姓名、账号标识、角色映射和秘密材料不得进入 tracker。
- [ ] 确认 Symphony 可复现的权威代码来源和基础分支。当前应以 `codex/work-order-core` 的已批准进度为候选，不得退回 `main`；本地领先的 `8e44e7c` 及本次文档更新须先成为所选来源可取得的已提交内容。同步远端、修改 remote 或创建外部资源仍须另行授权。
- [ ] 在上述两项明确后，为当前仓库单独设计、审阅并提交 `WORKFLOW.md`；不得直接复用旧 TPM 草案。配置保持单并发、独立工作区、`workspace-write`、按需批准和有限轮次，并要求每个 worker 先读本仓库指导/状态/交接、只处理一个有验收标准的 issue、保留 TDD 与验证证据、阻塞时停止且不得自行推送/合并/部署。
- [ ] 在用户分别批准 Symphony 试跑和非 `datetime` 端点切片后，以该切片做一次无外部副作用的端到端试跑；验证独立 clone、任务准入、RED→GREEN、专项/全量/Django check/迁移漂移/`codex-check`/`git diff --check`、结果回写，以及失败或外部阻塞不会被错误标记为完成。通过人工复核后再决定是否扩大可调度任务范围。

### P4：明确延后且仍未交付

- [ ] 完成 Task 19 剩余页面、API、导出、计划维护指标、点检整改指标、权限和生产数据接入；依赖切片未就绪前不得直接启动。
- [ ] 由 IT 验证正式 PostgreSQL、网络、TLS、备份、依赖来源和运维参数，关闭生产就绪缺口。
- [ ] 在获得正式生产数据量和延迟目标后复核故障明细归一逻辑的性能；当前约 200 台设备规模先保留 Python 归一实现。

## 新切片交付要求

- 先定义目标、范围、非目标和完成标准。
- 产品行为按 TDD 执行并保留 RED→GREEN 证据。
- 更新 `STATUS.md` 与对应 handoff；状态/指导文档变化后运行 `./scripts/codex-check`。
- 完成前运行相关专项、全量测试、Django check、迁移漂移检查和 `git diff --check`。
- 推送、合并或创建外部资源前取得当前用户明确授权。
