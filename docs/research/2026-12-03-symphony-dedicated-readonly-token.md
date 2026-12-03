# Symphony 专用只读 Token 方案研究

日期：2026-12-03
适用范围：`hw46hz2ddd-gif/TPM` 的 Symphony v0.0.3 受控试点

## 结论

短期、有人监督的 Native GitHub 试点可使用一个专门创建的 Fine-grained personal access token（PAT），仅选择 `hw46hz2ddd-gif/TPM`，仅授予 `Issues: Read-only` 和自动包含的 `Metadata: Read-only`，有效期建议 7 天。所有 Account 和 Organization 权限保持 `No access`，不授予 `Contents`、`Pull requests` 或任何写权限。

它适合试点，不适合作为长期生产凭据。长期无人值守运行应优先评估 GitHub App 及短期 installation token。

## 为什么需要 Token

Symphony v0.0.3 的 GitHub client 会从 `tracker.provider.token` 或 `GITHUB_TOKEN` 解析凭据；没有凭据时配置校验直接返回 `:missing_github_token`。README 所说的 `token` “optional”是指 WORKFLOW 字段可以省略并回退到环境变量，不表示支持匿名运行。

来源：[Symphony GitHub client](https://github.com/openai/symphony/blob/v0.0.3/elixir/lib/symphony_elixir/github/client.ex#L285-L297)、[Symphony README](https://github.com/openai/symphony/blob/v0.0.3/elixir/README.md#github-issues-adapter)

## 最小权限配置

| 项目 | 推荐值 |
| --- | --- |
| Token 类型 | Fine-grained personal access token |
| Token 名称 | `TPM Symphony pilot read-only` |
| Resource owner | `hw46hz2ddd-gif` |
| Repository access | Only select repositories → `TPM` |
| Expiration | 7 天；本次创建建议到 2026-12-10 |
| Repository permissions | `Issues: Read-only`、`Metadata: Read-only` |
| Account permissions | 全部 `No access` |
| Organization permissions | 全部 `No access` |

GitHub 官方说明 Fine-grained PAT 可限制到单一资源所有者、特定仓库和细粒度权限，并建议设置到期时间。`GET /repos/{owner}/{repo}/issues` 与单 Issue GET 需要 Issues read；创建、评论、改标签、关闭 Issue 等端点需要 Issues write。

来源：[管理 PAT](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens)、[Fine-grained PAT 所需权限](https://docs.github.com/en/rest/authentication/permissions-required-for-fine-grained-personal-access-tokens)

## 在本项目中的权限链

1. Symphony 宿主持有 Token，用它轮询 `open` Issue 并按 `codex-ready` 标签筛选。
2. `WORKFLOW.md` 只保存变量引用：`token: $TPM_SYMPHONY_GITHUB_TOKEN`，不保存秘密值。
3. Symphony 将 GitHub 令牌环境变量从 `codex app-server` 子进程环境移除。
4. Worker 仍能请求宿主侧 `github_api`；Symphony v0.0.3 接受 GET、POST、PATCH、PUT、DELETE，且没有把路径限制为 TPM。
5. 因此写入保护的最终执行点是 GitHub 权限层：Issues read 可以读取 Issue，但 Issue 创建、评论、标签变更和关闭应被拒绝。
6. Git push 另由禁用的 push URL、无 `Contents: Write` 权限、Worker `networkAccess: false` 和人工集成共同约束。

来源：[Symphony 环境变量清理](https://github.com/openai/symphony/blob/v0.0.3/elixir/lib/symphony_elixir/codex/app_server.ex#L192-L256)、[GitHub 动态工具方法](https://github.com/openai/symphony/blob/v0.0.3/elixir/lib/symphony_elixir/github/agent_tool.ex#L8-L36)

## 秘密存储与注入

- 不使用个人已有的广权限 `GITHUB_TOKEN`，也不复用 `gh auth token`。
- 不把 Token 粘贴到聊天、shell 脚本、`WORKFLOW.md`、`.env`、Git 配置、日志或提交中。
- 由用户在 GitHub 网页创建后，直接保存到 macOS 钥匙串；运行时只为 Symphony 进程注入 `TPM_SYMPHONY_GITHUB_TOKEN`。
- 进程退出后清除当前 shell 变量。日志和 Erlang crash dump 按敏感材料处理，因为宿主进程内存中曾存在 Token。
- 试点结束、疑似泄漏或权限设置错误时立即在 GitHub Developer settings 删除 Token。

GitHub 将 PAT 视同密码；Token 到期或撤销后不能恢复。有效 Token 若被推送到公开仓库或公开 gist，GitHub 会自动撤销。

来源：[管理 PAT](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens)、[Token 到期与撤销](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/token-expiration-and-revocation)

## 上线前验证

1. 人工复核 Token 页面：仅选 TPM、Issues read、Metadata read、7 天到期。
2. 用 Token 对 TPM Issue 列表执行 GET，期望 200。
3. 可选负向检查：向创建 Issue 端点发送缺少必填 `title` 的空对象。只读 Token 应得到 403/404；若意外具有写权限，也只能得到参数校验失败，不能创建 Issue。检查前后 Issue 数量不变。
4. 启动无合格 Issue 的 Symphony smoke test，确认配置、仪表盘和日志正常，随后立即停止。
5. 首次真实派工保持单并发、单轮、禁推送、禁网络，由人工在下一次轮询前停止进程并检查本地提交。
6. 检查 Codex 子进程只输出“令牌变量不存在”的布尔结果，禁止打印环境变量值。

## 能防止与不能防止的风险

能显著降低：Worker 修改/关闭 Issue、增删标签、评论、写仓库内容，以及 Token 泄漏后的私有仓库横向影响。

不能消除：Issue 文本中的提示注入、Worker 对本地工作区的错误修改、Symphony 宿主进程或 crash dump 泄密、任意 GitHub API 相对路径的只读访问、API 配额消耗。GitHub 明确说明 Fine-grained PAT 即使只选择一个仓库，仍始终具有对所有公开仓库的只读访问；Symphony 当前也未限制 `github_api` 路径前缀。

个人 PAT 请求共享持有者每小时 5,000 次的认证请求额度。120 秒轮询约 30 次/小时，单仓库单 Issue 试点远低于上限，但该额度与该用户其他 PAT/OAuth/GitHub App 用户请求共享。

来源：[创建 Fine-grained PAT 的仓库访问说明](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens#creating-a-fine-grained-personal-access-token)、[REST API 速率限制](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)

## 采用边界

本方案只授权读取和受控调度，不授权创建 GitHub 资源、写 Issue、推送、合并、部署或长期后台运行。可信操作端继续单独持有写权限，负责标签、Issue 生命周期、审查和集成。若需要自动评论、改标签或关闭 Issue，应另行设计受限写入代理或 GitHub App，不能扩大本 Token 权限后直接沿用。
