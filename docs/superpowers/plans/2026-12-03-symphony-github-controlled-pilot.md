# Symphony GitHub Issues Controlled Pilot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Establish a reproducible GitHub Issues–backed Symphony v0.0.3 pilot that dispatches exactly one approved metrics-validation issue into an isolated workspace, preserves a reviewable local commit, and integrates it only after human review.

**Architecture:** GitHub Issues is the durable task control plane and remote `codex/work-order-core` is the authoritative code baseline. Symphony polls with a dedicated seven-day Fine-grained PAT restricted to `hw46hz2ddd-gif/TPM` and `Issues: Read-only`/`Metadata: Read-only`, dispatches only open issues carrying `codex-ready`, runs one Codex turn in an isolated clone, and never receives issue-write or repository-push credentials. After the first claim becomes visible, a trusted operator removes and confirms absence of `codex-ready` before adding `codex-running`; the same operator performs comments, integration, pushes, and closure through a separate connection.

**Tech Stack:** OpenAI Symphony v0.0.3 macOS ARM64 release, Codex app-server, GitHub Issues, Git, Python 3.12, Django 5.2 LTS, PostgreSQL 16 baseline, uv.

**Spec:** `docs/superpowers/specs/2026-12-03-symphony-github-controlled-pilot-design.md`

## Global Constraints

- Work only on `codex/work-order-core`; never push to `main`.
- Current project guidance treats the configured GitHub connection as read-only. Any push requires a new explicit user authorization and a permitted write path; otherwise stop and let an authorized human push.
- Symphony must resolve `tracker.provider.token` only through `$TPM_SYMPHONY_GITHUB_TOKEN`, loaded from macOS Keychain for the process. Remove generic GitHub token aliases at startup; no literal token may appear in `WORKFLOW.md`, issue content, comments, logs, crash dumps, shell history, or commits.
- The pilot uses `tracker.required_labels: [codex-ready]`, `active_states: [open]`, `terminal_states: [closed]`, a 3600000 ms regular poll interval, `max_concurrent_agents: 1`, and `max_turns: 1`.
- The worker may modify only its issue workspace and must not push, merge, deploy, modify the source worktree, create PRs/issues, or mutate GitHub issue state.
- The trusted operator alone creates labels/issues, applies or removes `codex-ready`, writes issue comments, integrates the worker commit, pushes with approval, and closes the issue.
- Keep Task 5 identity data and all names, stable identifiers, role mappings, secrets, and factory-controlled material out of GitHub Issues and Symphony logs.
- Do not implement a custom Symphony adapter, sidecar, proxy, service auto-start, Redis/Celery, or product runtime scheduler in this plan.
- Product behavior changes use TDD. A successful Codex turn is not acceptance; the human must inspect the commit and observed verification output.
- PostgreSQL is not rerun for the period-type guard because validation occurs before ORM access and no model, migration, query, or database constraint changes. Record that the new 173-test baseline is verified only on SQLite; do not claim a PostgreSQL 173/173 result.

## Review Focus

- An open issue without `codex-ready` must never dispatch; Task 2 boots Symphony with no eligible issues and Task 4 keeps the pilot issue unlabeled until approval.
- The worker must not obtain GitHub mutation capability; Task 2 verifies the dedicated token has only Issue/Metadata read access and removes generic token aliases. Because an empty smoke test starts no Codex child, Task 5's dispatched worker confirms the custom secret variable is absent and reports only `absent`/`present`; logs are also inspected for denied/absent mutation use.
- A crash or writeback failure must not silently redispatch; Task 5 uses no auto-start and removes `codex-ready` immediately after the first claim. The one-hour regular poll window protects the active run from reconciliation, while the missing required label rejects the roughly one-second continuation retry. Restart remains forbidden until a human confirms the issue is ineligible and grants fresh authorization.
- A fresh issue workspace must clone `codex/work-order-core`, never `main`; Task 2 verifies the cloned branch and commit against `origin/codex/work-order-core`.
- `None`, strings, and `date` objects in either period endpoint must raise `ValueError`, while timezone-aware repeated-hour endpoints remain valid; Task 5 adds the invalid-type test and reruns the existing DST test.

---

## File Structure

- Create: `WORKFLOW.md` — versioned Symphony tracker, workspace, sandbox, hook, and worker-prompt contract.
- Create: `docs/research/2026-12-03-symphony-dedicated-readonly-token.md` — primary-source security boundary and operating note.
- Modify: `docs/superpowers/specs/2026-12-03-symphony-github-controlled-pilot-design.md` — record the v0.0.3 label/turn/token correction discovered during planning.
- Create: `docs/superpowers/plans/2026-12-03-symphony-github-controlled-pilot.md` — this execution plan.
- Modify in the issue workspace, then cherry-pick: `apps/workorders/tests/test_metrics.py` — runtime type regression test.
- Modify in the issue workspace, then cherry-pick: `apps/workorders/services/metrics.py` — explicit `datetime` type guard.
- Modify after accepted integration: `STATUS.md` — record pilot and metrics validation result while keeping Task 5 as the primary business blocker.
- Modify after accepted integration: `docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md` — close the metrics gap, update each applicable Symphony item from evidence, and recalculate counts without deleting or collapsing checklist entries.

### Task 1: Publish the Approved Documentation Baseline

**Files:**
- Existing commits only: `8e44e7c`, `0b91efa`, and the commit containing this plan/design correction.

**Interfaces:**
- Consumes: approved design and clean local `codex/work-order-core`.
- Produces: remote `origin/codex/work-order-core` at the same SHA as local HEAD, or a recorded permission blocker with no push attempt beyond the user's authorization.

- [ ] **Step 1: Verify the local documentation baseline**

Run:

```bash
./scripts/codex-check
git diff --check
git status --short --branch
git log --oneline origin/codex/work-order-core..HEAD
```

Expected: `codex-check: PASS`, no diff-check output, clean worktree, and only the reviewed handoff/design/plan commits ahead of `origin/codex/work-order-core`.

- [ ] **Step 2: Obtain a current push decision**

Ask the user to choose one authorized path: the user pushes the branch, or the user explicitly overrides the current read-only/no-push project note for this exact fast-forward push. If neither path is available, stop Task 1 and record the blocker; do not continue with a local-source fallback.

- [ ] **Step 3: Fast-forward the remote branch**

Only after explicit authorization, run:

```bash
git push origin codex/work-order-core
```

Expected: fast-forward update of `origin/codex/work-order-core`; no force push and no update to `main`.

- [ ] **Step 4: Verify the remote baseline**

Run:

```bash
git fetch origin codex/work-order-core
git rev-parse HEAD
git rev-parse origin/codex/work-order-core
```

Expected: both SHAs are identical.

### Task 2: Add and Smoke-Test the Symphony Workflow

**Files:**
- Create: `WORKFLOW.md`

**Interfaces:**
- Consumes: Task 1 remote branch, public repository clone URL, installed `/Users/louiswang/.local/bin/symphony`.
- Produces: local commit `chore: configure symphony github pilot` with a workflow that is parseable, read-only toward GitHub, single-agent, and unable to push.

- [ ] **Step 1: Create the exact YAML front matter in `WORKFLOW.md`**

```yaml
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
```

Use exactly the custom environment reference above. Do not add a literal token, `GITHUB_TOKEN`, `GH_TOKEN`, a classic PAT, or another credential source.

- [ ] **Step 2: Write the Markdown worker prompt**

Require the worker to:

- read `AGENTS.md`, `CONTEXT.md`, `STATUS.md`, `issues/README.md`, the current continuation handoff, the linked design/plan, and the issue body;
- verify it is on `codex/work-order-core` and work only in the supplied workspace;
- before any other command, test whether `TPM_SYMPHONY_GITHUB_TOKEN` is absent and report only `absent`/`present`, never the value; stop if it is present;
- implement only the issue's goal with TDD and preserve unrelated work;
- never call `github_api` for mutations, never push/merge/deploy/change remotes/create external resources, and never access paths outside the issue workspace;
- run exactly the issue's validation commands;
- create one local commit after checks pass;
- finish with a structured report containing changed files, local commit SHA, RED→GREEN evidence, exact command results, gaps, and blockers.

- [ ] **Step 3: Verify a fresh clone targets the authoritative branch**

Create a disposable directory with `mktemp -d`, run the same `git clone --branch codex/work-order-core --single-branch https://github.com/hw46hz2ddd-gif/TPM.git .` command inside it, then run:

```bash
git branch --show-current
git rev-parse HEAD
```

Expected: branch is `codex/work-order-core`; HEAD equals `origin/codex/work-order-core` from Task 1. Preserve the temporary path in the verification note and remove it only with explicit approval.

- [ ] **Step 4: Start Symphony for a no-dispatch smoke test**

After the user creates the approved Fine-grained PAT and saves it in macOS Keychain, load it into `TPM_SYMPHONY_GITHUB_TOKEN` without printing it. Confirm the variable is non-empty, then start in a PTY and keep the process visible:

```bash
test -n "${TPM_SYMPHONY_GITHUB_TOKEN:-}"
TPM_WORKFLOW_PATH="$(pwd -P)/WORKFLOW.md"
test "$(rg -c '^  interval_ms: 3600000$' "$TPM_WORKFLOW_PATH")" = "1"
env -u GITHUB_TOKEN -u GH_TOKEN -u GITHUB_ENTERPRISE_TOKEN -u GH_ENTERPRISE_TOKEN \
  TPM_REPO_URL=https://github.com/hw46hz2ddd-gif/TPM.git \
  TPM_BASE_BRANCH=codex/work-order-core \
  TPM_SYMPHONY_WORKSPACE_ROOT=/Users/louiswang/.local/share/symphony/workspaces/tpm \
  /Users/louiswang/.local/bin/symphony \
  --i-understand-that-this-will-be-running-without-the-usual-guardrails \
  --logs-root /Users/louiswang/.local/share/symphony/logs/tpm \
  --port 4403 \
  "$TPM_WORKFLOW_PATH"
```

Expected: after the user's explicit security acknowledgment, Symphony boots without YAML/config/auth errors, uses the verified absolute workflow path and custom read-only credential, and dispatches no issue.

- [ ] **Step 5: Smoke-test observability, then stop the service**

From a second command run:

```bash
curl -sS http://127.0.0.1:4403/api/v1/state
```

Expected: HTTP success with valid JSON and no running issue. Send Ctrl-C to the Symphony PTY and verify the process exits before continuing.

- [ ] **Step 6: Verify secret and write boundaries**

Run:

```bash
git diff --check
rg -n "token:|TPM_SYMPHONY_GITHUB_TOKEN|GITHUB_TOKEN|GH_TOKEN|git push|push-not-authorized|max_concurrent_agents|max_turns|interval_ms" WORKFLOW.md
```

Expected: exactly one token field references `$TPM_SYMPHONY_GITHUB_TOKEN`; no literal secret or generic GitHub token alias appears; push is disabled; concurrency is 1, turns are 1, interval is 3600000.

- [ ] **Step 7: Commit the workflow**

```bash
git add WORKFLOW.md
git commit -m "chore: configure symphony github pilot"
```

### Task 3: Publish and Re-Clone the Workflow Baseline

**Files:**
- Existing commit from Task 2.

**Interfaces:**
- Consumes: validated `WORKFLOW.md` commit.
- Produces: remote branch containing the workflow and a clean fresh clone that contains the same file.

- [ ] **Step 1: Re-run the documentation and diff gates**

Run `./scripts/codex-check`, `git diff --check`, and `git status --short --branch`.

Expected: PASS, no whitespace errors, clean worktree, branch ahead only by the workflow commit.

- [ ] **Step 2: Obtain explicit authorization and push**

After a new current-user authorization, run `git push origin codex/work-order-core`. If the configured connection remains read-only, stop and have an authorized human perform the push.

- [ ] **Step 3: Verify a clean clone contains the workflow**

Clone `codex/work-order-core` into a new disposable directory and run:

```bash
test -f WORKFLOW.md
git rev-parse HEAD
git status --short
```

Expected: `WORKFLOW.md` exists, HEAD equals the remote branch, and status is empty.

### Task 4: Provision GitHub Labels and the Pilot Issue

**Files:**
- None; external GitHub state only.

**Interfaces:**
- Consumes: Task 3 remote workflow and trusted operator GitHub connection.
- Produces: one reviewed, open pilot issue with verified mutation permissions and no dispatch label.

- [ ] **Step 1: Create the four repository labels**

Using the authenticated GitHub Labels UI, create:

- `codex-ready`, color `0E8A16`, description `Approved for Symphony dispatch`
- `codex-running`, color `1D76DB`, description `Claimed by a supervised Symphony run`
- `human-review`, color `FBCA04`, description `Agent result awaits human review and integration`
- `blocked`, color `D73A4A`, description `External input, permission, or environment blocks completion`

Do not create any other label or project resource.

- [ ] **Step 2: Create the actual pilot issue without labels**

Title: `[Symphony Pilot] Validate failure metrics period input types`

Body sections and exact intent:

- Goal: non-`datetime` `period_start` or `period_end` raises `ValueError`.
- In scope: `apps/workorders/services/metrics.py` and `apps/workorders/tests/test_metrics.py`.
- Out of scope: statistics semantics, filters, pages/APIs, models/migrations, Task 5/7/18/19 expansion, push/merge/deploy.
- Completion: RED→GREEN test, one local commit, metrics 13/13, SQLite full 173/173, system check, migration drift, `codex-check`, and `git diff --check`.
- Blocking edges: remote workflow baseline present; no identity, MES, calendar, or production data required.
- Authorization: worker may edit/commit only in its isolated workspace and may not mutate GitHub or push.

- [ ] **Step 3: Use the same issue for permission preflight**

With the trusted operator connection:

1. add a comment identifying the permission preflight;
2. add `blocked`;
3. replace labels with an empty set;
4. close as `not_planned`;
5. reopen with state reason `reopened`;
6. add a second comment recording success.

Expected: every mutation succeeds, the issue ends open with no labels, and no separate probe issue exists. If any mutation fails, add no `codex-ready` label and stop.

- [ ] **Step 4: Review the issue and obtain dispatch approval**

Show the final issue body and permission evidence to the user. Do not add `codex-ready` until the user explicitly approves this issue's dispatch.

### Task 5: Run the One-Issue Symphony Pilot and Produce the Fix

**Files:**
- Modify in issue workspace: `apps/workorders/tests/test_metrics.py:1-114`
- Modify in issue workspace: `apps/workorders/services/metrics.py:42-52`

**Interfaces:**
- Consumes: approved pilot issue, remote workflow, current 12-test metrics/172-test SQLite baseline.
- Produces: stable issue workspace, local worker commit `fix: validate metrics period input types`, structured result evidence, and issue in `human-review` or `blocked`.

- [ ] **Step 1: Add the dispatch label and start the supervised service**

Before changing Issue #2, fetch `origin/codex/work-order-core` and verify its tracked `WORKFLOW.md` contains exactly one `interval_ms: 3600000`; a fresh clone must show the same value. In the operator worktree, resolve the absolute `TPM_WORKFLOW_PATH`, confirm it is the tracked file at the reviewed HEAD, confirm its interval is also 3600000, and record that path and commit. Never start with a `WORKFLOW.md` from the preserved `GH-2` issue workspace or an unverified checkout.

Establish a run-scoped log boundary before service start so every `Starting agent run` record for the target issue can be counted through shutdown. Only after fresh explicit authorization for this exact issue, the trusted operator removes `blocked` and confirms it is absent, then adds `codex-ready`. Load the approved dedicated read-only Token from Keychain and start Symphony with the exact Task 2 command, the recorded absolute workflow path, port 4403, and no auto-start mechanism.

- [ ] **Step 2: Observe the claim and immediately disarm eligibility**

Poll `http://127.0.0.1:4403/api/v1/state` until the pilot issue is running. As the first safety action, remove `codex-ready` and confirm it is absent; only then add `codex-running`. Confirm the issue is open with `codex-running` and without `codex-ready` before leaving the run unattended. The current worker may finish within the one-hour regular poll window, while the missing required label makes the roughly one-second continuation retry ineligible.

- [ ] **Step 3: Write the failing runtime-type test**

Add `date` to the existing `datetime` import and add:

```python
def test_rejects_non_datetime_period_endpoints(self):
    invalid_periods = (
        (None, self.period_end),
        (self.period_start, None),
        ("2026-12-01T00:00:00Z", self.period_end),
        (self.period_start, "2026-12-02T00:00:00Z"),
        (date(2026, 12, 1), self.period_end),
        (self.period_start, date(2026, 12, 2)),
    )
    for period_start, period_end in invalid_periods:
        with self.subTest(period_start=period_start, period_end=period_end):
            with self.assertRaises(ValueError):
                query_failure_metrics(
                    period_start=period_start,
                    period_end=period_end,
                )
```

- [ ] **Step 4: Run the new test to verify RED**

Run:

```bash
DEBUG=true uv run python manage.py test apps.workorders.tests.test_metrics.FailureMetricsTests.test_rejects_non_datetime_period_endpoints --settings=config.test_settings --verbosity 2
```

Expected: nonzero result because current code leaks `AttributeError` from `timezone.is_aware`; preserve the observed traceback in the worker report.

- [ ] **Step 5: Implement the minimal type guard**

At the start of `_validate_period(period_start: datetime, period_end: datetime) -> tuple[datetime, datetime]`, add one explicit `isinstance(..., datetime)` check for both endpoints and raise `ValueError("period_start and period_end must be datetimes")` before calling `timezone.is_aware`. Do not alter the existing timezone-aware or ordering checks.

- [ ] **Step 6: Run targeted GREEN and the DST regression**

Run:

```bash
DEBUG=true uv run python manage.py test \
  apps.workorders.tests.test_metrics.FailureMetricsTests.test_rejects_non_datetime_period_endpoints \
  apps.workorders.tests.test_metrics.FailureMetricsTests.test_compares_repeated_hour_period_endpoints_by_instant \
  --settings=config.test_settings --verbosity 2
```

Expected: 2 tests pass.

- [ ] **Step 7: Run the complete issue verification**

Run:

```bash
DEBUG=true uv run python manage.py test apps.workorders.tests.test_metrics --settings=config.test_settings --verbosity 1
DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 1
DEBUG=true uv run python manage.py check
DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings
./scripts/codex-check
git diff --check
```

Expected: metrics 13/13, SQLite 173/173, system check 0 issues, `No changes detected`, `codex-check: PASS`, and no diff-check output.

- [ ] **Step 8: Commit the worker result and emit the structured report**

```bash
git add apps/workorders/tests/test_metrics.py apps/workorders/services/metrics.py
git commit -m "fix: validate metrics period input types"
```

Report the commit SHA, changed files, RED traceback, each GREEN command/result, and the explicit statement that PostgreSQL 173/173 was not rerun.

- [ ] **Step 9: Stop after the current worker exits and hand off**

As soon as the current worker exits, stop the Symphony PTY and verify the process exited. Because `codex-ready` was removed after claim, any later continuation retry is ineligible. Inspect the run-scoped records from the boundary captured in Step 1 through shutdown and require exactly one dispatch for the target issue, evidenced by exactly one `Starting agent run` record. Only after that count is proven may the trusted operator replace `codex-running` with `human-review`, inspect the stable workspace and commit, and write the structured evidence to the issue.

Failure branch: stop the process, confirm `codex-ready` is absent, replace `codex-running` with `blocked`, preserve workspace/logs, and require a new user authorization before any restart. If `codex-ready` cannot be removed and confirmed promptly after claim, if a second dispatch is recorded, or if the dispatch count is indeterminate, take this blocked path rather than accepting the result.

### Task 6: Integrate the Reviewed Commit and Update Project State

**Files:**
- Modify by cherry-pick: `apps/workorders/tests/test_metrics.py`
- Modify by cherry-pick: `apps/workorders/services/metrics.py`
- Modify: `STATUS.md`
- Modify: `docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md`

**Interfaces:**
- Consumes: reviewed worker commit SHA and `human-review` issue.
- Produces: authoritative local branch containing the fix, fresh local verification, an evidence-updated continuation checklist that preserves all current entries, and a documentation commit.

- [ ] **Step 1: Inspect the worker commit**

Run `git -C <issue-workspace> show --stat --check <worker-sha>` and inspect the full diff. Reject any file outside the two metrics paths or any missing RED/GREEN evidence.

- [ ] **Step 2: Cherry-pick the approved commit**

Run `git cherry-pick <worker-sha>` in the authoritative worktree. On any conflict, stop and use the repository's merge-conflict workflow; do not resolve by discarding either side.

- [ ] **Step 3: Re-run authoritative verification**

Repeat all commands from Task 5 Step 7 in the authoritative worktree.

Expected: 13 metrics tests and 173 SQLite tests pass; all finite checks pass. Do not claim a new PostgreSQL run.

- [ ] **Step 4: Update `STATUS.md`**

Record:

- the metrics runtime-type guard and 13/173 SQLite baseline;
- the Symphony v0.0.3 one-issue pilot, workspace isolation, local worker commit, human integration, and GitHub issue number;
- PostgreSQL 173/173 was not rerun because the guard executes before ORM access;
- Task 5 remains the primary business blocker and Symphony does not authorize other backlog work.

- [ ] **Step 5: Update the continuation handoff**

- Mark the non-`datetime` `ValueError` item complete.
- Update each currently pending P3 item only when its own acceptance evidence exists: published claim-then-disarm workflow verified from a fresh clone, a newly authorized Issue #2 run with exactly one dispatch, and the completed end-to-end pilot result.
- Preserve every existing checklist entry, including the current 20-item structure, and recalculate complete/pending totals from the checkboxes. Do not restore the superseded 17-item count or merge the three safety gates into one item.
- Record actual commits, issue URL, observed Symphony version, exact verification results, permission boundaries, and remaining push/production blockers.

- [ ] **Step 6: Verify and commit the documentation**

Run `./scripts/codex-check` and `git diff --check`, then:

```bash
git add STATUS.md docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md
git commit -m "docs: record symphony pilot result"
```

### Task 7: Publish the Accepted Result and Close the Issue

**Files:**
- Existing integrated code and documentation commits.

**Interfaces:**
- Consumes: clean authoritative worktree, passing Task 6 verification, issue in `human-review`.
- Produces: remote branch at accepted HEAD and closed completed issue with evidence.

- [ ] **Step 1: Obtain a new explicit push authorization**

Show the commit list and exact verification results. If no permitted write path exists, leave the issue in `human-review`, record the blocker, and stop.

- [ ] **Step 2: Push and verify the authoritative branch**

Run:

```bash
git push origin codex/work-order-core
git fetch origin codex/work-order-core
git rev-parse HEAD
git rev-parse origin/codex/work-order-core
```

Expected: fast-forward push and identical SHAs.

- [ ] **Step 3: Finalize the GitHub issue**

Trusted operator adds a final comment with authoritative commit SHAs, 13/173 SQLite results, remaining PostgreSQL note, and links to the design/plan/handoff. Replace labels with an empty set and close the issue with state reason `completed`.

- [ ] **Step 4: Final repository check**

Run `git status --short --branch`.

Expected: clean `codex/work-order-core` tracking `origin/codex/work-order-core` with no ahead/behind count. Leave Symphony stopped; do not delete the issue workspace or logs without separate approval.
