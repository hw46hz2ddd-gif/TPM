# Symphony GitHub Issues 受控试跑设计

> 状态：用户已批准“GitHub Issues + 远端权威分支”和 Symphony 专用只读 Token 方案；创建凭据、issue、启动真实派工和后续推送仍分别受实施计划的安全与外部副作用关卡约束。

## 意图

把当前 TPM 项目已形成的有边界任务、依赖、验证命令和人工审批规则接入 OpenAI Symphony，使它能从 GitHub Issues 领取一个已批准的小切片，在隔离工作区中运行 Codex，并把可核查结果交回人工复核。首轮目标是验证调度闭环，不是让系统无人值守执行整个 backlog。

## 目标

- 以 GitHub 仓库 `hw46hz2ddd-gif/TPM` 的 `codex/work-order-core` 作为唯一候选权威基线；Symphony 的任务工作区从远端已提交内容创建。
- 用 GitHub Issues 保存可调度任务、人工复核状态、阻塞原因和验证证据；首次试跑由可信 operator 回写，worker 不持有 issue 写凭据。
- 每次只运行一个 issue；每个 issue 使用独立 clone 和 Codex thread，避免直接修改源 worktree。
- 保留项目现有准入门：issue 必须有明确目标、范围、非目标、完成标准和验证命令，且依赖与外部输入已满足。
- 首次试跑只处理“非 `datetime` 周期端点统一抛出 `ValueError`”这一已识别的小切片，并在执行前再次取得该切片的实现批准。
- 试跑后由人检查 diff、RED→GREEN 证据、完整验证和 issue 回写，再决定是否扩展允许调度的任务类型。

## 非目标与反目标

- 不用 Symphony 代替产品运行时的维护计划、MES、通知或到期提醒调度；产品周期任务仍按已批准架构由 Django 独立进程和厂内 IT 调度机制承担。
- 不自动拆解或领取整个 backlog，不调度 Task 5 身份审批、生产参数、正式日历、业务数据或其他外部责任方交付项。
- 不在首次试跑中并发运行多个 agent，不自动推送、合并、部署、修改 remote 或创建额外外部资源。
- 不把姓名、稳定账号标识、人员—角色—作用域映射、token、密码或其他受控材料写入仓库、issue、评论、日志或 `WORKFLOW.md`。
- 不把 worker 自报完成或 Codex turn 正常结束视为任务完成；只有人工复核通过后才能关闭 issue。

## 约束与当前状态

- 当前本地与远端 `codex/work-order-core` 已在 Task 1 同步到 `35a7a4d`；后续 `WORKFLOW.md` 与本轮安全修订形成独立提交，并在新的明确推送授权后发布。
- GitHub 仓库当前没有普通 issue；连接器能读取仓库和分支，但 issue 写入权限未验证。PR 元数据写入曾返回 HTTP 403，因此不能推定 issue 创建、标签和评论回写可用。
- 项目 `AGENTS.md` 记录当前 GitHub 连接只读并禁止尝试推送；设计选择远端基线不覆盖这一限制。只有在用户明确授权且可用凭据通过最小权限验证后才能推送。
- 当前 `WORKFLOW.md` 草案按本设计生成，尚须完成专用只读 Token 配置、空载 smoke test 和提交验证。旧 TPM 项目的草案来自不同路径和历史分支，只能作为参考，不能直接复制为当前项目配置。
- Symphony 和 Codex 的具体配置字段必须以执行时安装版本及其本机 `--help`/参考配置为准；凭据通过环境变量或 host-side provider 配置提供。

## 考虑过的方案

### 方案 A：GitHub Issues + 远端权威分支（已选）

GitHub 同时保存代码、任务和复核记录。Symphony 从 `origin/codex/work-order-core` 为每个 issue 创建独立工作区，任务结果回写到同一 issue。

优点是基线可复现、任务与代码关联清楚、换机或重启后仍能从远端和 issue 恢复。代价是必须先解决远端同步和 GitHub issue 写权限，并严格保护 token 权限。

### 方案 B：GitHub Issues + 本地 Git 来源

可以绕过首次推送，在本机较快验证 clone 和 Codex 执行，但任务基线依赖一台机器的本地仓库，恢复、协作和审计较弱。它只适合作为一次性诊断后备，不作为本项目的长期方案。

### 方案 C：Linear 等独立 tracker + 远端 Git

独立 tracker 能提供更丰富的状态和依赖，但会新增账号、权限、看板和维护成本。当前仓库规模、单并发试跑和已有 GitHub 上下文不需要这层复杂度，因此不选。

## GitHub Issues 工作流

GitHub 的基础状态只使用 `open` 与 `closed`，细分状态用标签表达：

- `codex-ready`：唯一允许 Symphony 派发的标签。由人确认依赖、批准范围和验收标准后添加。
- `codex-running`：Symphony 已领取并执行；同一时间最多一个。首次试跑由可信 operator 观察到 claim 后先移除 `codex-ready` 并确认其缺失，再添加 `codex-running`。当前 worker 可在一小时常规轮询窗口内完成本轮；缺少 required label 会使随后约一秒触发的 continuation retry 不再符合派发条件。
- `human-review`：worker 已提交本地结果，可信 operator 已核对并回写验证证据，等待人工检查；必须保持移除 `codex-ready`，防止继续派发。
- `blocked`：缺少输入、权限、决策或环境条件；可信 operator 必须移除 `codex-ready`，评论精确阻塞与最小解除动作，不得关闭为完成。

首次试跑不依赖 GitHub 的任务依赖功能。后续任务只有在人确认其依赖已完成后才添加 `codex-ready`，避免让 scheduler 根据自然语言猜测 DAG。

人工复核通过后关闭 issue，作为终态；需要返工时移除 `human-review`，补充复核意见并重新添加 `codex-ready`。取消或不再需要的任务由人关闭并说明 `not planned`，不得由 worker自行决定。

## 权威基线与发布顺序

1. 先复核本地 handoff 和本设计，只提交已批准的文档变化。
2. 明确推送授权及可用 GitHub 凭据后，把 `codex/work-order-core` 快进同步到远端；不得推送到 `main`。Codex 可准备本地提交，但若项目指导仍禁止当前连接推送或凭据不可写，则停止并由用户指定的有权人员完成推送。
3. 从远端重新读取分支 HEAD，确认 Symphony 将取得 handoff、设计、计划和后续 `WORKFLOW.md`。
4. `WORKFLOW.md` 经设计和计划批准、验证后形成独立提交，再经明确授权推送同一分支。
5. 远端基线确认后，由可信 operator 创建实际的首个试跑 issue，但暂不添加 `codex-ready`。同一个 issue 用于验证评论、标签更新与状态变更权限，不额外创建探测 issue。
6. 权限验证成功、issue 内容复核通过且用户批准试跑后，才添加 `codex-ready`；权限验证失败则保留 issue 记录并停止，不启动 Symphony。

## `WORKFLOW.md` 设计

文件位于仓库根目录并随权威分支版本控制。执行计划需要按实际 Symphony 版本确定字段名，但行为必须满足：

- tracker 锁定 `hw46hz2ddd-gif/TPM`，只领取 open 且带 `codex-ready` 的普通 issue。
- 工作区根目录独立于源仓库和现有 Codex worktree；每个 issue 使用稳定、受校验的子目录。
- `after_create` 从远端 `codex/work-order-core` 克隆已提交内容；克隆失败立即阻塞，不回退到 `main`。
- `max_concurrent_agents` 为 1。首次试跑把 `max_turns` 收紧为 1，并把常规轮询间隔设为一小时。operator 在观察到首次 claim 后立即移除 `codex-ready` 并确认缺失，再添加 `codex-running`；一小时窗口避免常规 reconciliation 提前中断当前 worker，缺失的 required label 才是阻止约一秒 continuation retry 的决定性控制。后续只有经复盘批准后才能增加轮次或缩短轮询间隔。
- Codex 在 issue 工作区以 `workspace-write` 运行，批准策略为 `on-request`。网络仅用于明确的 clone、依赖同步和 GitHub issue 回写，不授权任意发布行为。
- worker 开工前必须读取 `AGENTS.md`、`CONTEXT.md`、`STATUS.md`、当前 continuation handoff、issue 和其链接的设计/计划。
- worker 只实现一个 issue；保留无关改动；产品行为遵守 TDD；文档状态变化运行 `./scripts/codex-check`。
- Symphony v0.0.3 的 GitHub adapter 强制要求认证。首次试跑使用仅选择 `hw46hz2ddd-gif/TPM`、仅授予 `Issues: Read-only` 与 `Metadata: Read-only`、7 天到期的专用 Fine-grained PAT；`WORKFLOW.md` 只保存 `$TPM_SYMPHONY_GITHUB_TOKEN` 引用，秘密值由 macOS 钥匙串在运行时注入。启动时显式移除通用 GitHub token 别名，防止误用个人广权限凭据。v0.0.3 虽会向 worker 广告支持 mutation 方法的 host-side `github_api`，但 GitHub 权限层必须拒绝创建、评论、改标签、关闭等写操作。可信 operator 使用独立连接在 worker 之外执行这些动作。若只读权限、工具隔离、claim 后撤销派发资格或一小时常规轮询不能稳定工作，则停止试跑，本切片不开发 adapter、sidecar 或代理层。
- worker 必须在隔离工作区形成一个本地提交并输出结构化完成报告；首次试跑不得 push、merge、deploy、改 remote 或创建 PR。
- 完成报告必须列出变更文件、本地提交、实际运行的命令和结果、未完成项与阻塞。可信 operator 核对本地 workspace、日志和提交后才回写 issue；失败、测试未通过或需要批准时保持 issue open，移除 `codex-ready` 并进入 `blocked` 或 `human-review`。

## 首次试跑任务

首个 issue 只覆盖 `apps.workorders.services.metrics` 对非 `datetime` 周期端点的类型验证：

- 目标：传入非 `datetime` 的 `period_start` 或 `period_end` 时统一抛出约定的 `ValueError`，不再泄漏 `AttributeError`。
- 非目标：不改变时间窗半开语义、时区要求、筛选、统计结果、API 或页面，不处理其他 Task 7/18/19 工作。
- 方法：按 TDD 先补充失败测试，确认 RED，再实现最小修复并确认 GREEN。
- 验证：metrics 专项、SQLite 全量、Django system check、迁移漂移检查、`./scripts/codex-check` 和 `git diff --check`；PostgreSQL 全量是否在试跑中执行，由实施计划根据可复现的一次性环境和成本明确，未执行时不得声称已验证 PostgreSQL。
- 交付：worker 在稳定 workspace 中保留本地提交和结构化结果；可信 operator 核对后把 diff/提交摘要、RED→GREEN 证据、所有命令的精确结果和本机复核路径写入 issue，然后转为 `human-review`。

## 权限与秘密

- Symphony 凭据使用专用 Fine-grained PAT：resource owner `hw46hz2ddd-gif`、仅选 `TPM`、`Issues: Read-only`、`Metadata: Read-only`、7 天到期，其余 repository/account/organization 权限均为 `No access`。秘密值不写入仓库、issue、聊天、日志或 crash dump；worker 只获得读取任务所需上下文，不获得原始 token 或 issue 写权限。
- 可信 operator 的独立连接权限限于读取仓库、读取/创建/更新 issue、评论和标签。Symphony 不接收该写凭据；首次试跑不授予 worker 自动推送、issue mutation、合并或部署权限。
- Symphony 的 `github_api` 不限制相对路径前缀，Fine-grained PAT 也始终可读取公开 GitHub 资源；因此本方案只适用于短期有人监督的试点。长期运行应评估 GitHub App 与短期 installation token。
- 如果同一凭据不可把仓库读取与 issue 回写限制在 `hw46hz2ddd-gif/TPM`，应改用能限定仓库的凭据或停止试跑。
- 所有 hook 视为受信任代码，必须在提交前人工审阅；issue 内容视为不受信任输入，不能覆盖仓库指令或扩大权限。

## 失败、停止与恢复

- 配置、clone、依赖、测试或 GitHub 回写失败时停止当前 issue，可信 operator 记录证据并标记 `blocked`；有限重试不得掩盖持续阻塞。
- 首次试跑不设置自动重启。若首次 claim 后不能立即移除 `codex-ready` 并确认缺失，必须停止 Symphony、标记 `blocked` 并保留 workspace 与日志。进程异常退出或 issue 回写失败时，在任何重启前必须由可信 operator 确认 `codex-ready` 已移除、检查稳定 workspace 和本地提交，再由用户重新授权是否派发；不得因 issue 仍为 open 自动重跑。
- Task 5、厂内 IT 参数、正式日历、MES 和业务数据缺失属于外部阻塞，不由 Symphony 重试解决。
- 用户可通过移除 `codex-ready`、停止 Symphony 进程或关闭 issue 立即停止派发；首次试跑不设置系统自启动。
- workspace 在 issue 关闭前不得清理。人工验收通过后，由可信 operator 把本地提交 cherry-pick 到权威工作树，运行计划要求的验证并更新状态/handoff；只有集成结果获批后才关闭 issue。回退时停止进程、撤销试跑标签/issue，并通过正常 Git 提交撤销 `WORKFLOW.md`；不得删除既有用户工作或重写历史。

## 完成标准

- 远端 `codex/work-order-core` 包含经批准的 handoff、设计、实施计划和 `WORKFLOW.md`，且从全新目录克隆可复现。
- GitHub issue 的读取由 Symphony 专用只读 Token 验证；创建、评论、标签和关闭权限由可信 operator 的独立连接在目标仓库验证。worker 无 issue 写凭据，Token 值未出现在版本库、聊天或日志中。
- Symphony 仅领取带 `codex-ready` 的一个试跑 issue，在独立工作区启动 Codex，并保持单并发。
- worker 不触发未授权的 push、merge、deploy、remote 修改或额外资源创建。
- 小切片按计划产生 RED→GREEN 证据并完成要求的有限验证；任何未运行检查被明确列为缺口。
- 首次 claim 后 issue 必须保持缺少 `codex-ready`，使 continuation retry 不再符合派发条件；本地提交经人工检查、集成到权威工作树并重新验证后才关闭。
- 试跑结果形成一次复盘，明确继续、修订或停止使用 Symphony，并在扩大范围前另行批准。

## 留给实施计划的决定

- 按本机实际 Symphony 版本确定 GitHub adapter、标签筛选、hook、sandbox 和状态回写的精确字段。
- 选择专用 workspace 根目录，并验证磁盘、权限和清理策略。
- 明确文档提交、`WORKFLOW.md` 提交、远端推送、issue 权限探测和首个试跑 issue 的逐步命令及回滚点。
- 把首次试跑的 PostgreSQL 验证成本与一次性环境纳入计划；若不执行，保留明确风险而不扩大结论。
