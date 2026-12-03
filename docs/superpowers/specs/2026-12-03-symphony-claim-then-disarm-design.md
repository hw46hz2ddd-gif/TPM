# Symphony Claim-Then-Disarm Design

**Date:** 2026-12-03  
**Status:** Approved by user  
**Scope:** Correct the one-issue pilot dispatch guard; do not resume Issue #2 in this design step.

## Intent

Prevent Symphony v0.0.3 from dispatching the same open issue repeatedly after a normal one-turn worker exit. The pilot remains supervised and uses the existing dedicated read-only GitHub Token. A trusted operator removes dispatch eligibility as soon as the first worker claim is observable, so Symphony's one-second continuation retry cannot start another worker.

## Goals

- Dispatch one explicitly approved issue into exactly one worker run.
- Keep the worker's GitHub credential read-only and keep all tracker mutations outside the worker.
- Preserve the active worker after dispatch eligibility is removed.
- Make the safe label state and abort conditions explicit and verifiable.

## Non-goals

- Do not patch or fork Symphony.
- Do not add a write-capable Token, automated GitHub mutation, process supervisor, or system auto-start.
- Do not resume Issue #2, remove its `blocked` label, integrate its partial workspace, or authorize any other backlog issue as part of implementing this safeguard.
- Do not change product behavior in `apps/workorders`.

## Anti-goals

The change is a failure if the same issue can remain eligible after its first claim, if the worker gains tracker-write access, or if an operator must win the one-second continuation-retry race after the turn finishes.

## Constraints and confirmed behavior

- Symphony v0.0.3 treats `max_turns: 1` as a per-run limit, not a per-issue dispatch limit.
- A normal run ending while the issue remains open and eligible schedules a continuation retry after about one second; the configured polling interval does not control that retry.
- An issue missing `codex-ready` is not a retry candidate.
- Regular reconciliation can stop an active worker that no longer matches the required label. Therefore the normal polling interval must be long enough that the supervised first run finishes before the next reconciliation.
- The dedicated Token remains restricted to GitHub Issues/Metadata read access. A trusted operator performs label changes through a separate authenticated connection.

## Approaches considered

1. **Claim, then immediately remove `codex-ready` — selected.** This uses the existing required-label eligibility check as a one-shot latch. It is the smallest change and preserves the read-only credential boundary. Its trade-off is a short supervised action immediately after claim.
2. **External one-shot process supervisor — rejected for this slice.** It could stop Symphony after the first completion, but would introduce a process/log monitor and still face a roughly one-second termination race if used alone.
3. **Patch Symphony continuation behavior — rejected.** This could provide a native terminal state after `max_turns`, but would create a maintained fork for a controlled pilot.

## Selected operating sequence

Implementation updates `WORKFLOW.md` from a 120-second regular polling interval to **3,600,000 ms (one hour)** and corrects the pilot documentation that previously assumed the next regular poll controlled continuation retries.

For a future, separately authorized pilot run:

1. Confirm Symphony is stopped and the target issue is open, reviewed, and not currently eligible.
2. Obtain explicit authorization for that exact issue, then have the trusted operator remove `blocked` if applicable and add `codex-ready`.
3. Start Symphony without auto-start and observe `/api/v1/state` until that issue appears in the running set.
4. As the first safety action after claim, the trusted operator removes `codex-ready`. Only after its absence is confirmed may the operator add `codex-running` for visibility.
5. Confirm the issue is open with `codex-running` and without `codex-ready`. The active worker may finish its current run; the missing required label makes the subsequent continuation retry ineligible.
6. Stop Symphony after the worker exits. Verify no listener or worker remains before inspecting the workspace.
7. On a completed, reviewable result, replace `codex-running` with `human-review`. On any failure or incomplete result, replace it with `blocked`. Do not restore `codex-ready` without a new explicit authorization.

The one-hour interval is a guard against regular reconciliation interrupting the active worker; it is not the mechanism that prevents continuation. Removing `codex-ready` is the decisive control.

## Abort and recovery rules

- If the claim is not observable, do not change labels speculatively; stop Symphony and investigate.
- If `codex-ready` cannot be removed and its absence confirmed promptly after claim, stop Symphony immediately, mark the issue `blocked`, and preserve the workspace and logs.
- Never leave a supervised run unattended until `codex-ready` is confirmed absent.
- A crash, timeout, incomplete test run, or missing commit is not completion. Preserve evidence and require fresh authorization before another dispatch.

## Verification and completion criteria

The safeguard implementation is complete when finite checks show:

- `WORKFLOW.md` has `interval_ms: 3600000`, `max_concurrent_agents: 1`, `max_turns: 1`, and `required_labels: [codex-ready]` with the dedicated Token reference unchanged.
- The controlled-pilot design, plan, handoff, and progress ledger no longer instruct the operator to retain `codex-ready` through the first turn or rely on a 120-second stop window.
- The documented state transition is `codex-ready` → first claim observed → no `codex-ready` + `codex-running` → `human-review` or `blocked`.
- `./scripts/codex-check` passes.
- No live Symphony service is started, no GitHub label is changed, and Issue #2 remains blocked during safeguard implementation.

## Builder decisions left open

The implementation plan may choose the smallest text/config edits and exact finite inspection commands. It may not add automation, credentials, a live dispatch, or product-code changes without returning for a new design decision and authorization.
