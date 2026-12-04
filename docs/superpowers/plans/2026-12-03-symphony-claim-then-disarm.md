# Symphony Claim-Then-Disarm Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the failed stop-before-next-poll assumption with a supervised claim-then-disarm contract that makes one approved GitHub issue ineligible immediately after its first Symphony claim.

**Architecture:** `codex-ready` remains the sole dispatch gate. The trusted operator removes it immediately after observing the first claim, then adds `codex-running`; a one-hour regular polling interval prevents reconciliation from interrupting the active first run, while the missing required label rejects Symphony's one-second continuation retry. This slice changes configuration and operating documentation only and performs no live dispatch.

**Tech Stack:** Symphony v0.0.3 YAML/Markdown workflow, GitHub Issues labels, repository Markdown, shell-based finite verification.

**Spec:** `docs/superpowers/specs/2026-12-03-symphony-claim-then-disarm-design.md`

## Global Constraints

- Keep `tracker.required_labels` exactly `[codex-ready]`, `max_concurrent_agents` exactly `1`, and `max_turns` exactly `1`.
- Set `polling.interval_ms` exactly to `3600000`; this protects the active run from regular reconciliation but does not prevent continuation retries.
- Keep the tracker credential reference exactly `$TPM_SYMPHONY_GITHUB_TOKEN`; do not add a write-capable credential or generic token alias.
- The decisive one-shot control is: first claim observed, remove and confirm absence of `codex-ready`, then add `codex-running`.
- Do not start Symphony, change any GitHub label, resume Issue #2, edit product code, integrate its partial workspace, push, merge, or deploy in this implementation slice.
- Issue #2 must remain open and `blocked`; any later dispatch requires a new explicit user authorization.

## Review Focus

- A stale `120000` interval could allow regular reconciliation to interrupt the disarmed active worker; Task 1's static assertion pins the value to `3600000`.
- A changed or additional required label could make claim-then-disarm ineffective; Task 1 inspects the complete tracker gate block and asserts the one required label.
- A changed Token reference could weaken the read-only boundary; Task 1 asserts the exact custom environment-variable reference and scans for generic token aliases.
- Old instructions to retain `codex-ready` or stop before the next poll could recreate repeated dispatch; Task 2 scans all affected tracked documents for those exact stale instructions.
- An accidental live action or product edit could expand this documentation-only slice; Task 2 verifies the diff scope, confirms no Symphony listener/process exists, and performs a read-only check that Issue #2 is still open with only `blocked` among the pilot control labels.

---

### Task 1: Correct the Scheduler Contract

**Files:**
- Modify: `WORKFLOW.md:1-20`
- Modify: `docs/superpowers/specs/2026-12-03-symphony-github-controlled-pilot-design.md:49-85,103-110`
- Modify: `docs/superpowers/specs/2026-12-03-symphony-claim-then-disarm-design.md:1-6`

**Interfaces:**
- Consumes: confirmed Symphony v0.0.3 behavior that normal `max_turns` completion schedules a roughly one-second continuation retry while the issue remains eligible.
- Produces: a published configuration contract with `interval_ms: 3600000` and an approved label lifecycle that later runbooks and operators can rely on.

- [ ] **Step 1: Run the new interval assertion to verify the current contract fails**

Run:

```bash
test "$(rg -c '^  interval_ms: 3600000$' WORKFLOW.md)" = "1"
```

Expected: nonzero because the current workflow still contains `interval_ms: 120000`.

- [ ] **Step 2: Set the regular polling interval to one hour**

In `WORKFLOW.md`, replace only `interval_ms: 120000` with `interval_ms: 3600000`. Preserve the repository, custom Token reference, required label, active/terminal states, workspace hooks, concurrency, turn limit, sandbox, and worker contract unchanged.

- [ ] **Step 3: Correct the original controlled-pilot design**

Update the label lifecycle and scheduling sections so they state:

- after the first claim is visible, the trusted operator removes `codex-ready` and confirms it is absent before adding `codex-running`;
- the active first run continues under the one-hour regular polling window;
- the missing required label, not the polling interval, makes the one-second continuation retry ineligible;
- inability to remove and confirm `codex-ready` is an immediate stop-and-block condition;
- a new dispatch still requires fresh explicit user authorization.

Remove the obsolete claims that `codex-ready` must remain through the active run and that the operator can safely stop between 120-second polls.

- [ ] **Step 4: Record design approval**

Ensure `docs/superpowers/specs/2026-12-03-symphony-claim-then-disarm-design.md` has status `Approved by user` without changing its selected approach or scope.

- [ ] **Step 5: Run contract assertions**

Run:

```bash
test "$(rg -c '^  interval_ms: 3600000$' WORKFLOW.md)" = "1"
test "$(rg -c '^    - codex-ready$' WORKFLOW.md)" = "1"
test "$(sed -n '/^  required_labels:/,/^  active_states:/p' WORKFLOW.md | rg -c '^    - ')" = "1"
test "$(rg -c '^  max_concurrent_agents: 1$' WORKFLOW.md)" = "1"
test "$(rg -c '^  max_turns: 1$' WORKFLOW.md)" = "1"
test "$(rg -c 'token: \$TPM_SYMPHONY_GITHUB_TOKEN$' WORKFLOW.md)" = "1"
if rg -n '\bGITHUB_TOKEN\b|\bGH_TOKEN\b' WORKFLOW.md; then
  echo "Generic GitHub token alias found" >&2
  exit 1
fi
if rg -n '在本轮结束前保留 `codex-ready`|120 秒|120-second' docs/superpowers/specs/2026-12-03-symphony-github-controlled-pilot-design.md; then
  echo "Stale dispatch instruction found" >&2
  exit 1
fi
```

Expected: every `test` returns zero; both conditional scans find no forbidden text and do not enter their failure branches.

- [ ] **Step 6: Review and commit the contract**

Run:

```bash
git diff --check
git diff -- WORKFLOW.md docs/superpowers/specs/2026-12-03-symphony-github-controlled-pilot-design.md docs/superpowers/specs/2026-12-03-symphony-claim-then-disarm-design.md
git add WORKFLOW.md docs/superpowers/specs/2026-12-03-symphony-github-controlled-pilot-design.md docs/superpowers/specs/2026-12-03-symphony-claim-then-disarm-design.md
git commit -m "fix: disarm symphony issue after claim"
```

Expected: no diff-check errors; the diff contains only the approved configuration and design-contract changes; one local commit is created.

### Task 2: Reconcile the Runbook and Durable Project State

**Files:**
- Modify: `docs/superpowers/plans/2026-12-03-symphony-github-controlled-pilot.md:1-32,299-397`
- Modify: `docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md:73-110`
- Modify but do not stage if ignored: `.superpowers/sdd/2026-12-03-symphony-github-controlled-pilot/progress.md`
- Retain: `docs/superpowers/plans/2026-12-03-symphony-claim-then-disarm.md`

**Interfaces:**
- Consumes: Task 1's exact contract: one-hour regular polling and remove-confirm-add label ordering.
- Produces: one consistent operator procedure, an evidence-backed incident record, an updated handoff task list, and finite proof that this slice performed no live dispatch.

- [ ] **Step 1: Run the stale-instruction scan to verify the current documentation fails**

Run:

```bash
rg -n '120000|120-second|retaining `codex-ready`|保留 `codex-ready`|下一次轮询前|before the next scheduler poll' docs/superpowers/plans/2026-12-03-symphony-github-controlled-pilot.md docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md
```

Expected: matches in the original pilot plan, including the 120-second polling contract, the instruction to retain `codex-ready`, and the stop-before-next-poll handoff.

- [ ] **Step 2: Correct the original pilot implementation plan**

Update its architecture, constraints, Task 2 workflow value, and Task 5 operator steps to use the following exact ordering:

1. add `codex-ready` only after explicit authorization and start the supervised service;
2. observe the target issue in `/api/v1/state` running state;
3. remove `codex-ready` and confirm absence;
4. add `codex-running` and confirm the issue is open with `codex-running` but without `codex-ready`;
5. allow the current worker run to finish, then stop Symphony and verify it exited;
6. replace `codex-running` with `human-review` for a reviewable completion or `blocked` for any incomplete result.

State explicitly that a normal completed run schedules a roughly one-second continuation retry and that missing `codex-ready` rejects it. Remove the old stop-before-120-second-poll assumption. Preserve every product-code test, validation command, local-commit requirement, human integration gate, and explicit PostgreSQL disclosure.

- [ ] **Step 3: Update the handoff and pending-task checklist**

In the Symphony assessment and task list, record:

- the first pilot exposed repeated continuation dispatch because `max_turns: 1` is per run;
- Symphony was stopped, Issue #2 remains `blocked`, and the partial workspace/logs are preserved;
- the approved safeguard is claim, remove and confirm `codex-ready`, then add `codex-running`, with a one-hour regular poll interval;
- safeguard implementation is a prerequisite; resuming Issue #2 remains a separate unchecked item requiring explicit authorization;
- the project remains suitable only for supervised, single-concurrency, human-admitted slices, not unattended backlog execution.

Do not mark the product fix or pilot complete.

- [ ] **Step 4: Append the incident ruling to the progress ledger**

Append entries that cite the observed repeated-dispatch evidence and the source-level cause: normal `max_turns` completion schedules a one-second continuation retry independent of regular polling. Record the approved resolution and the rule that no live restart or label mutation occurs in this safeguard slice. Keep the ledger out of `git add` if repository ignore rules exclude it.

- [ ] **Step 5: Run documentation and configuration verification**

Run:

```bash
for file in \
  WORKFLOW.md \
  docs/superpowers/specs/2026-12-03-symphony-github-controlled-pilot-design.md \
  docs/superpowers/plans/2026-12-03-symphony-github-controlled-pilot.md \
  docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md
do
  if rg -n '120000|120-second|retaining `codex-ready`|在本轮结束前保留 `codex-ready`|下一次轮询前|before the next scheduler poll' "$file"; then
    echo "Stale dispatch instruction found in $file" >&2
    exit 1
  fi
done
rg -n '3600000|one hour|one-hour|一小时|1 小时' WORKFLOW.md docs/superpowers/specs/2026-12-03-symphony-github-controlled-pilot-design.md docs/superpowers/plans/2026-12-03-symphony-github-controlled-pilot.md docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md
rg -n 'remove.*`codex-ready`|移除.*`codex-ready`' docs/superpowers/specs/2026-12-03-symphony-github-controlled-pilot-design.md docs/superpowers/plans/2026-12-03-symphony-github-controlled-pilot.md docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md
./scripts/codex-check
git diff --check
```

Expected: every per-file stale scan finds nothing; each positive scan shows the corrected contract in all relevant documents; `codex-check: PASS`; no diff-check output.

- [ ] **Step 6: Verify the no-live-action boundary**

Run read-only host checks for port `4403` and processes matching Symphony, the GH-2 worker workspace, or the pilot's BEAM runtime.

Expected: no listener and no pilot worker/service process. Do not treat the normal Codex desktop app-server as a Symphony worker.

Using the existing authenticated, read-only GitHub access, inspect Issue #2 without changing it.

Expected: Issue #2 is open, has `blocked`, and has none of `codex-ready`, `codex-running`, or `human-review`. If external state differs, stop and report it; do not repair labels without explicit authorization.

- [ ] **Step 7: Review scope and commit the reconciled documentation**

Run:

```bash
git status --short
git diff --name-only HEAD
git diff -- docs/superpowers/plans/2026-12-03-symphony-github-controlled-pilot.md docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md docs/superpowers/plans/2026-12-03-symphony-claim-then-disarm.md
```

Expected: no `apps/`, migrations, dependency files, or secrets are changed. The ignored progress ledger may remain outside `git status`; the plan itself and the two reconciled tracked documents are the only changes after Task 1's commit.

Commit:

```bash
git add docs/superpowers/plans/2026-12-03-symphony-claim-then-disarm.md docs/superpowers/plans/2026-12-03-symphony-github-controlled-pilot.md docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md
git commit -m "docs: correct symphony one-shot runbook"
```

Expected: one local documentation commit. Do not push; publication remains a separately authorized action.
