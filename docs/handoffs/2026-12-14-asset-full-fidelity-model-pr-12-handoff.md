# Asset Full-Fidelity Model PR #12 Handoff

- **Date:** 2026-12-14
- **Repository:** `hw46hz2ddd-gif/TPM`
- **Worktree:** `/Users/louiswang/.codex/worktrees/task9-approved-preflight/TPM`
- **Branch:** `codex/task9-approved-remediation-preflight`
- **Base:** `main@451838f`
- **Implementation head:** `35a4dd68b252d3f3ff5d10363d76dd1b3d66a614`
- **Pull request:** [#12 — feat: add full-fidelity asset approval model](https://github.com/hw46hz2ddd-gif/TPM/pull/12)

## Current state

The implementation is pushed and PR #12 is open. GitHub reports that the branch can be automatically merged. Keep this worktree and branch available until review feedback is resolved and the PR is merged.

The model slice adds the complete approved asset storage shape, the schema-only `assets.0003_asset_full_fidelity` migration, Version 1 `AssetApprovalSnapshot` evidence, semantic validation and application-level append-only ORM guards. A fresh whole-branch review reported two Critical and four Important findings; all were fixed together in commit `35a4dd6` and reverified.

The detailed model contract, deployment drain requirement, changed files and original verification narrative remain in [the implementation handoff](2026-12-13-asset-full-fidelity-model-handoff.md).

## Verification at handoff

- SQLite: **293/293 tests passed**; the final post-commit run completed in 1.794s.
- PostgreSQL 16.15: **293/293 tests passed in 2.550s** against a disposable local server.
- Django system check: no issues.
- Migration drift: `No changes detected`.
- `git diff --check`: passed.
- `./scripts/codex-check`: passed.
- The disposable PostgreSQL server, test database and temporary directory were cleaned up.

## Explicit data boundary

No real workbook was opened during this model implementation. No preview or import command ran, no business `Asset` or `AssetApprovalSnapshot` was created, and none of the 70 reviewed rows was imported. The next data-changing slice still requires a separately designed and approved controlled conversion/import service.

## Review rulings

1. The Task 1 migration test was retained as post-migration verification because the approved plan placed it after migration implementation; named constraints received their own RED-to-GREEN coverage. The cost is that the no-backfill migration test did not have an independent RED phase.
2. Work-order migration tests pin their asset migration target to `assets.0003` to avoid a historical application-state mismatch. Future cross-application migrations must likewise declare the relevant target when required.
3. Privileged SQL and low-level raw fixture loading are outside the documented application-manager append-only contract and can bypass those guards.
4. Whole-batch graph validation, business conflict resolution and plain `bulk_create` validation are deferred to the separately approved controlled-import service. Direct premature bulk creation could store invalid evidence.
5. Formula provenance after a workbook cell has already been reduced to a Python string remains the responsibility of workbook preflight. A caller that bypasses preflight could otherwise treat formula-derived text as static input.
6. Real reviewed workbooks, actual import execution and production readiness remain outside this no-import model slice; later import and production validation may expose additional assumptions.

## Deferred minor coverage

The implementation behavior was reviewed as correct, but future maintenance may add redundant regression assertions for protected parent deletion, model-level invalid criticality, persisted independence of commissioning value and year, and post-migration asset count.

## Continuation procedure

1. Open PR #12 and inspect review comments and required checks.
2. Address feedback in this existing worktree; do not create a replacement branch unless explicitly requested.
3. Rerun the most relevant focused tests, then the full SQLite suite and, for database-constraint changes, the disposable PostgreSQL suite.
4. Push review fixes to `codex/task9-approved-remediation-preflight` and update this handoff if the contract or risk boundary changes.
5. Merge only after review and required checks pass. After merge, update repository status documentation and prepare a new merged-state handoff before removing the worktree.
6. Do not begin or execute controlled import from this handoff; that remains a separate design and approval decision.

## Preserved user-owned file

The pre-existing untracked `docs/handoffs/2026-12-11-task-9-pr-11-merged-handoff.md` remains user-owned. It must not be modified, staged, committed or deleted as part of PR #12 work.
