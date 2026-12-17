# 工单核心项目续接交接

**日期：** 2026-12-04（Asia/Shanghai）

**最新更新：** 2026-12-07（Asia/Shanghai）

**续接目标：** 从已合并的 `origin/main@0722e3c` 保持 Task 19A 与 P2 周期类型守卫基线稳定，优先取得 Task 5 身份及平台/运维输入；若外部输入仍未到达，只推进一个明确批准的、无阻塞的小切片。

## 从这里开始

1. 在仓库根目录先读 `AGENTS.md`、`CONTEXT.md` 和 `STATUS.md`。
2. 从最新 `origin/main` 创建新的有界分支或工作树；运行 `git status --short --branch`，并确认基线包含 merge commit `0722e3c`。不要在保留的 `codex/work-order-core` 或 P2 工作树上继续累积新切片。
3. 读取 [Task 19A 功能交接](2026-12-02-failure-metrics-service-handoff.md)；统计口径、接口和验证证据以该文档为准。
4. 检查 [Task 5 身份输入确认表](2026-12-02-task-5-identity-input-request.md)和[平台与运维输入确认表](2026-12-04-task-5-platform-operations-input-request.md)是否已有完整批准。身份输入未批准时不得实现身份、角色授权或权限矩阵；平台/运维输入未批准时不得推定生产版本、网络/TLS、容量、性能、备份或恢复值。
5. 若 Task 5 仍阻塞，在改代码前从 backlog 选择并批准一个独立切片；原 Task 7 既有字段、状态与迁移兼容数据字典候选已作为 Task 7A 交付，后续切片须重新选择和批准。

完成上述五步且下一切片目标、非目标和完成标准明确后，才进入新的设计或实现流程。

## Git 与 PR 状态

- PR #3 产品分支与工作树暂时保留，供合并后状态对齐和必要追溯；后续代码切片仍须从最新 `origin/main` 另建有界分支或工作树。
- 保留分支：`codex/work-order-core`；远端 head 为 `7634ec918e463e6b3cdee635330c99131dd9ffaa`，不得在未获授权时删除。
- PR：[hw46hz2ddd-gif/TPM#1](https://github.com/hw46hz2ddd-gif/TPM/pull/1)，本次只读 GitHub 核验为 merged/closed，merge commit 为 `691595928ab5f79952a9998eb4fdc511cbc37bd0`。
- PR：[hw46hz2ddd-gif/TPM#3](https://github.com/hw46hz2ddd-gif/TPM/pull/3)，已 merged/closed，merge commit 为 `c3fd18f455cefb59c5ce0b56fed202bc4f58d9f8`；被合并 head 为 `d62f8c157f95a2190ad9a07da22b6fa818316e28`。
- PR：[hw46hz2ddd-gif/TPM#4](https://github.com/hw46hz2ddd-gif/TPM/pull/4)，已 merged/closed，merge commit 为 `0722e3cf8043ee3e3c4a4267d426cf4655e206f7`；被合并 head 为 `b7d14ee148c866cea129c65bf5290a87adb3914b`。
- PR：[hw46hz2ddd-gif/TPM#6](https://github.com/hw46hz2ddd-gif/TPM/pull/6)，Task 9 只读预检已 merged/closed；merge commit 为 `8e85c226b572fd143a565c70cb1144e70e948776`，被合并 head 为 `bf68393822c7a476fd1e510a2356a2e9f83e1da5`。
- `origin/main`：`8e85c226b572fd143a565c70cb1144e70e948776`；已核验包含 PR #1、PR #3、PR #4、PR #5 与 PR #6 的被合并提交。
- Task 19A 功能提交：`d6a4842`；交付文档提交：`ccc4e30`；DST 重复小时修复：`119c810`；发布状态同步：`27db999`。
- Task 7A 设计提交：`45456cb`；执行计划：`5585cdc`；数据字典：`a99ea92`；状态同步：`8e88c39`；审阅修正：`4be7732`。
- 当前状态刷新：`d411a2e`；PostgreSQL 171 项回归记录：`1bff902`；组合筛选回归测试与 172 项基线：`d36ffa7`。
- PR #1 的最终被合并 head 包含续接交接、安全加固、Task 7A、Task 19A 和 172 项验证基线；PR 标题与正文已更新，原 HTTP 403 阻塞及旧 101 项测试描述均已被取代。
- GitHub 未返回该 head 的 Actions workflow run；当前没有 CI 结果可替代本地验证。

## 已完成基线

- Task 18A：通用工单状态机、版本控制和状态事件。
- Task 18B：维修详情、停机时间、处置/原因/恢复守卫和验收条件。
- Task 18C：报告事实、有效故障/点检整改/排除分类及重复关联。
- Task 5：身份及平台/运维输入确认包均已准备，并于 2026-12-07 按用户决定标记为暂定/延后；真实身份、授权、生产平台和运维参数尚未批准或实现。
- Task 9：`MD_Equipment` 源工作簿只读预检已通过 PR #6 合并至 `main`；整改审核工作簿生成器随后产生本地 git-ignored 审核件。设备工程师已批准 70 个唯一 Asset ID，解决 22 个重复 ID 组，批准关键度 A/B/C=`31/39/0`、个人责任人和生产线/工序等规范字段。固定 pristine/reviewed 工作簿对已通过零 ORM 的只读预检并生成四表预览；[PR #11](https://github.com/hw46hz2ddd-gif/TPM/pull/11) 待审。未执行数据库导入。
- Task 7A：完成 [当前模型数据字典基线](../data-dictionary/2026-12-03-current-model-baseline.md)；只覆盖已实现模型，Task 7 整体仍为部分完成。
- Task 19A：完成内部只读故障统计服务；Task 19 整体仍未完成。
- P2 周期类型守卫：已通过 PR #3 合并到 `main`；非 `datetime` 周期端点统一抛出 `ValueError`，不改变 Task 19 的其余范围。

Task 19A 的设计、接口和非目标见：

- `docs/superpowers/specs/2026-12-02-failure-metrics-service-design.md`
- `docs/superpowers/plans/2026-12-02-failure-metrics-service.md`
- `docs/handoffs/2026-12-02-failure-metrics-service-handoff.md`

## 最新验证证据

- metrics 专项：13/13 通过。
- Django 全量：当前分支 252/252 通过，包含整改工作簿生成、reviewed-workbook 预检、预览渲染、命令和最终边界加固回归。
- Django system check：0 issues。
- 迁移漂移检查：`No changes detected`。
- `./scripts/codex-check`：PASS。
- `git diff --check`：PASS。

此前的一次性 PostgreSQL 16.15 实例在 `127.0.0.1:55439` 应用全部迁移并以生产设置运行当时的 172 项套件，172/172 通过，包含 12 项 failure metrics 测试；Django system check 为 0 issues。验证后服务器已停止，端口已释放，临时目录 `/private/tmp/tpm-filter-mismatch-pg.HP6ZPU` 已删除。该历史结果未包含本次新增的类型守卫回归测试，也不替代工厂生产版本与环境验收。

## 当前阻塞与边界

- **首要阻塞：** Task 5 的身份提供方、稳定目录标识、人员/角色/作用域映射、职责分离、生命周期和授权审计，以及生产运行时、依赖、网络/TLS、容量、性能、备份与恢复目标尚未获批。
- **Task 9 导入仍未授权：** 70 台资产字段审核和只读预检已经完成，但 PR #11 尚待审阅/合并，当前 `Asset` 模型也不能保存全部批准字段。必须另行批准模型扩展或受控导入设计；不得直接导入源文件、审核件或预览。
- **Task 19 未完成：** 页面、API、导出、计划维护指标、点检整改指标、权限、生产数据、MES 和生产日历均未交付。
- **生产未就绪：** 正式 PostgreSQL、网络、TLS、备份、依赖来源和运维参数仍需 IT 验证。
- **性能观察项：** 当前服务在 Python 中归一有效故障明细；在约 200 台设备范围内暂接受，正式看板出现代表性历史量和延迟目标后再决定下推查询。

## 下一步决策

当前路径：Task 5 按用户决定暂定/延后。先审阅并合并 PR #11，不扩大其只读边界；随后另行选择并批准 `Asset` 模型扩展或受控导入切片，确保全部批准字段不被静默丢弃。在新设计和授权前不得导入源工作簿、审核工作簿或预览。

Task 5 恢复路径：后续在厂内受控位置分别完成并批准身份输入与平台/运维输入；取得脱敏批准状态后，为真实身份授权、生产部署和运维验收分别编写独立设计与计划。

备用路径：非 `datetime` 周期端点切片已按 TDD 完成并通过 PR #3 合并。Task 5 仍无输入时，下一切片必须重新选择并取得明确批准；不要自动扩展 Task 7 后续模型或 Task 19 看板/导出，也不要猜测工厂身份、日历、MES 或部署参数。

## 长任务调度方案适配性

这里必须区分两个调度层：

- **项目开发调度：** 之前研究的 OpenAI Symphony 以 issue tracker 作为持久任务队列，轮询可执行 issue，为每项任务创建独立 Git 工作区，并在其中启动 Codex；它适合把已批准、边界明确、可独立验证的切片逐项派发。
- **产品运行调度：** 本项目已批准的应用架构是在同一 Django 代码库中提供独立周期任务进程，由厂内 IT 的既有任务调度机制定期调用；首期不增加 Redis/Celery。它服务于后续 MES 读取、维护计划触发、通知和到期提醒，不应由 Symphony 代替。

结论：**本项目适合对 Symphony 做单并发、人工准入和人工验收的受控试跑，但当前不适合让它无人值守地连续执行整个 backlog。**GitHub Issues、远端 `codex/work-order-core`、适配后的 `WORKFLOW.md`、专用只读 Token 和可信 operator 写入路径均已建立。首次 Issue #2 试跑暴露出 v0.0.3 的 `max_turns: 1` 只限制单次 agent run；正常结束会在约一秒后安排 continuation retry，与常规轮询间隔无关。P2 产品修复已通过 PR #3 合并到 `main`；Symphony 已停止，Issue #2 保持 `blocked`，部分 RED 测试 workspace 与日志均已保留，受控端到端试跑仍未完成。

已批准的防护是把常规轮询间隔改为一小时，并在观察到首次 claim 后先移除 `codex-ready`、确认缺失，再添加 `codex-running`。缺失的 required label 阻止 continuation retry；一小时窗口只用于避免常规 reconciliation 提前中断当前 worker。若恢复 Issue #2，仍须另行取得明确授权，并继续保持单并发、独立克隆、`workspace-write` 和按需批准；推送、合并、部署、修改 remote 或创建外部资源也仍须分别授权。

## 待完成任务清单

当前共 23 项：已完成 13 项，待完成 10 项。以下复选框同时保留已完成轨迹和当前未完成事项；未完成项不代表已批准开始实现。每次只选择一个边界明确的小切片；进入代码工作前仍须确认该切片的目标、范围、非目标和完成标准。

### P0：解除首要外部阻塞

- [ ] 由 IT、业务、信息安全与运维在厂内受控位置完整填写并批准 Task 5 身份输入确认表和平台/运维输入确认表；所有必需项须为“已确认”或有理由的“不适用”，逐项能追溯到各表批准明细，并完成整体批准。
- [ ] 取得可公开记录的脱敏受控填写件编号和批准状态后，仅把该状态同步到仓库；不得提交姓名、稳定账号标识、人员—角色—作用域映射或任何秘密材料。
- [ ] Task 5 批准后，为真实账号到操作人员、维护人员、设备工程师和工段长的映射，以及报告、分类、撤销、提交、退回和关闭授权，编写独立设计与实施计划；批准前不得实现或推定生产权限模型。

### P1A：Task 9 业务数据审核与只读预检

- [x] 完成 70 个唯一 Asset ID 的业务审核，明确解决 22 个重复 ID 组，批准关键度 A/B/C=`31/39/0`、个人责任人、生产线/工序及其他规范字段；70 个父资产 ID 暂空，2 个空序列号均有审核备注。
- [x] 对固定 pristine/reviewed 工作簿对执行零 ORM 的只读预检，生成 git-ignored 四表导入预览并完成 252 项回归、系统检查、迁移漂移和仓库门禁验证；[PR #11](https://github.com/hw46hz2ddd-gif/TPM/pull/11) 已创建，仍待审阅和合并。
- [ ] 在 PR #11 审阅/合并后，另行选择并批准下一 Task 9 切片：扩展 `Asset` 模型以保存全部批准字段，或设计明确处理当前模型缺口的受控导入。未取得新设计和授权前不得导入预览或修改数据库记录。

### P1B：已完成的 Task 7A 候选切片

- [x] 对照 backlog 审阅 Task 7 的既有字段、状态/事件定义和迁移兼容数据字典候选，确认它不依赖未批准身份、生产参数、MES 或厂内日历。
- [x] 把 Task 7 候选收敛为一个可独立验收的小切片，明确目标、范围、非目标和完成标准，并在改代码前取得用户明确批准。
- [x] 交付 [Task 7A 当前模型数据字典基线](../data-dictionary/2026-12-03-current-model-baseline.md)；后续责任人、风险、计划、MES、点检、通知和通用审计模型不在本切片内，Task 7 整体仍为部分完成。

### P2：验证与已知质量缺口

- [x] 在一次性 PostgreSQL 16.15 环境对当前 172 项基线执行完整回归；172/172 通过，包含 12 项 metrics 测试，迁移与 system check 正常，临时服务器、端口和目录均已清理。
- [x] 将非 `datetime` 周期端点统一为约定的 `ValueError`，并以 TDD 覆盖 `None`、字符串、`date` 和整数在起止端点的位置；metrics 13/13、SQLite 173/173、system check 和迁移漂移检查均通过，PR #3 已合并到 `main@c3fd18f`。
- [x] 增加设备与产线组合筛选故意不匹配的 metrics 用例，确认 attributed/unattributed 事件和汇总均为空；通过临时 mutation 验证该用例能捕获忽略第二个筛选条件的回归，生产服务无需修改。
- [x] 更新 PR #1 的标题和正文，使其反映 Task 19A、Task 7A、172 项验证及受控 Symphony 试跑基线；此前的 HTTP 403 已不再阻塞此事项，PR 随后通过 merge commit 合并到 `main`。

### P3：Symphony 项目执行调度准备

- [x] 选择并批准 GitHub Issues tracker、项目范围、可执行/人工复核/终态、人工依赖准入和最小权限凭据；专用 Fine-grained PAT 仅限 `TPM` 的 Issues/Metadata 只读，可信 operator 使用独立连接回写，Task 5 身份材料不得进入 tracker。
- [x] 确认并发布 Symphony 初始可复现代码来源：远端 `codex/work-order-core` 包含 `85cf755` 工作流基线并完成当时的全新 clone 核对；该分支现已合并到 `main`。未来恢复仍须对实际运行来源做新的 fresh-clone 校验。
- [x] 为当前仓库设计、审阅并提交 `WORKFLOW.md`，完成无可执行 issue 的启动/状态/停止 smoke test；配置保持单并发、独立工作区、`workspace-write`、按需批准、有限轮次、只读 tracker Token 和禁用 push remote。
- [x] 复盘首次 Issue #2 试跑的重复 continuation dispatch，确认 `max_turns: 1` 是每次 run 的限制，并采用 claim 后移除 `codex-ready`、确认该标签已缺失，再添加 `codex-running` 的防护；常规轮询间隔改为一小时。本项只完成配置与文档防护，不代表产品修复或端到端试跑完成。
- [ ] claim-then-disarm 加固已发布并合并；恢复 Issue #2 前仍须从实际运行来源做新的 fresh clone，确认 `WORKFLOW.md` 的常规轮询为 `3600000`，并记录 Symphony 实际使用的绝对 workflow 路径和提交；不得使用保留的 `GH-2` workspace 中的旧副本。
- [ ] 在新的明确授权下恢复 Issue #2：先保持 `blocked` 且不具备派发资格；授权后才移除并确认 `blocked` 缺失、添加 `codex-ready` 并启动 Symphony，首次 claim 后立即按已批准顺序撤销派发资格。运行前建立日志边界，停止后须证明目标 issue 恰好只有一次 dispatch；出现第二次或无法确定计数时保持 `blocked`。不得自动复用之前的授权。
- [ ] 以已完成的非 `datetime` 产品修复为目标完成单次端到端受控试跑；验证独立 clone、唯一一次任务准入、RED→GREEN、专项/全量/Django check/迁移漂移/`codex-check`/`git diff --check`、本地提交与结果回写。通过人工复核后再决定是否集成以及是否扩大可调度任务范围。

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
