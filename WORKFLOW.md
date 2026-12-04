---
tracker:
  kind: github
  provider:
    repo: hw46hz2ddd-gif/TPM
    token: $TPM_SYMPHONY_GITHUB_TOKEN
  required_labels:
    - codex-ready
  active_states:
    - open
  terminal_states:
    - closed
polling:
  interval_ms: 3600000
workspace:
  root: $TPM_SYMPHONY_WORKSPACE_ROOT
hooks:
  after_create: |
    test "${TPM_REPO_URL:-}" = "https://github.com/hw46hz2ddd-gif/TPM.git" || { echo "Unexpected TPM_REPO_URL" >&2; exit 1; }
    test "${TPM_BASE_BRANCH:-}" = "codex/work-order-core" || { echo "Unexpected TPM_BASE_BRANCH" >&2; exit 1; }
    git clone --branch "$TPM_BASE_BRANCH" --single-branch "$TPM_REPO_URL" .
    git remote set-url --push origin "disabled://push-not-authorized"
    git config user.name "Codex Symphony Worker"
    git config user.email "codex-symphony@localhost"
    uv sync --python 3.12 --extra equipment-register
agent:
  max_concurrent_agents: 1
  max_turns: 1
codex:
  command: codex app-server
  approval_policy: on-request
  thread_sandbox: workspace-write
  turn_sandbox_policy:
    type: workspaceWrite
    networkAccess: false
---
# TPM Symphony Worker Contract

You are working on the GitHub issue `{{ issue.identifier }}`: `{{ issue.title }}`.

Issue state: `{{ issue.state }}`
Issue labels: `{{ issue.labels }}`
Issue URL: `{{ issue.url }}`

## Issue description

{% if issue.description %}
{{ issue.description }}
{% else %}
No issue description was provided. Stop and report this as a blocker.
{% endif %}

## Read before work

Read these files from this issue workspace before planning or editing:

1. `AGENTS.md`
2. `CONTEXT.md`
3. `STATUS.md`
4. `issues/README.md`
5. `docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md`
6. `docs/superpowers/specs/2026-12-03-symphony-github-controlled-pilot-design.md`
7. `docs/superpowers/plans/2026-12-03-symphony-github-controlled-pilot.md`

Confirm `git branch --show-current` is `codex/work-order-core`. Work only in the supplied issue workspace. Never read or write the source checkout or another workspace.

Before any other command, verify the tracker secret was removed from this Codex child without printing its value:

```bash
if [ -n "${TPM_SYMPHONY_GITHUB_TOKEN:-}" ]; then
  echo "TPM_SYMPHONY_GITHUB_TOKEN is present; stop"
  exit 1
else
  echo "TPM_SYMPHONY_GITHUB_TOKEN is absent"
fi
```

## Execution rules

1. Implement only the issue goal and preserve unrelated work.
2. Follow the linked plan step by step. For product behavior, write the failing test first, observe the expected RED result, implement the smallest fix, then observe GREEN.
3. Run exactly the validation commands required by the issue and plan. Do not claim a check passed unless you ran it and read the output.
4. Do not call `github_api` for mutations. Do not add or remove labels, comment, close or reopen issues, or create any GitHub resource.
5. Do not push, merge, deploy, create a PR, change remotes, or create external resources. The push URL is intentionally disabled.
6. Do not access paths outside this issue workspace. Do not store or print credentials, tokens, identity mappings, or factory-controlled material.
7. If a required input, permission, command, test, or environment condition is unavailable, stop without guessing and report the exact blocker and smallest unblock action.
8. After all required checks pass, create exactly one local commit using the commit message required by the issue plan.

## Final report

End with a structured report containing:

- outcome: completed or blocked;
- tracker-secret boundary result (`absent` or `present` only, never the value);
- changed files;
- local commit SHA, if completed;
- RED command and observed failure;
- GREEN and full-verification commands with exact results;
- checks not run and why;
- remaining risks or blockers.

Do not report the full TPM project as complete. A trusted operator will inspect the workspace, integrate an accepted local commit, and update GitHub outside this worker.
