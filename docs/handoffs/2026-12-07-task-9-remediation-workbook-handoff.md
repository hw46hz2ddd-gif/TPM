# Task 9 remediation workbook handoff

Use this handoff when resuming the equipment-data remediation and controlled-import work after 2026-12-07.

## Resume point

- Repository: `/Users/louiswang/.codex/worktrees/failure-metrics-period-types/TPM`
- Branch: `codex/task9-remediation-workbook-design`
- Current HEAD: `c90a82c` (`fix: atomically install remediation workbook output`)
- Remote baseline: `origin/main` at `407824b` (PR #7 merge)
- Remote access remains read-only for this work; no implementation commits were pushed.
- Worktree was clean at handoff. The generated workbook is intentionally git-ignored.

Read `CONTEXT.md` before domain or architecture changes and `STATUS.md` before selecting further work.

## Delivered outcome

The branch implements a read-only remediation-workbook flow for the supplied `TE_TPM_Database.xlsx`:

- the source preflight exposes all equipment candidates and source headers without database writes;
- the renderer produces `说明与摘要`, `资产确认`, and `重复冲突明细` sheets;
- source values are preserved, formula-like strings are neutralized, illegal XML controls are replaced, and Excel's 32,767-character cell limit is enforced;
- approval columns and `审核备注` remain blank for authorized business review;
- the management command writes through an invocation-unique sibling temporary file and installs the completed output atomically with no overwrite, so competing output files are preserved;
- project status, backlog, and continuation documentation record the local review artifact and the remaining approval/import gates.

Implementation commits after the plan:

- `591f4d5` — expose source asset candidates
- `eb61b72` — build remediation workbook
- `f63305e` — reject oversized remediation cell text
- `3de5648` — add remediation workbook command
- `c6cfc34` — consolidate cleanup ownership
- `2d8db8f` — hand off the real-data review workbook
- `c90a82c` — atomically install command output without overwrite

## Local review artifact

- Source, read-only: `/Users/louiswang/Library/CloudStorage/坚果云-louiswongwzl@163.com/我的坚果云/TE_TPM_Database.xlsx`
- Generated artifact: `artifacts/generated/TE_TPM_Database-remediation.xlsx`
- Artifact SHA-256 at handoff: `5038fe2810f2fd212e55f355d9a5d471f4313302d3f089162108024171fd9332`
- Git status for the artifact: ignored by `/artifacts/generated/`; it was never staged or committed.

Verified source and output facts:

- 100 candidate rows and 70 distinct nonblank Asset IDs;
- 22 duplicate groups, 30 extra duplicate rows, and 52 duplicate-detail rows;
- 100 missing-criticality rows and 100 owner-review rows;
- source owner codes `ASSY`, `GRI`, and `PUN`;
- 70 confirmation rows and no blank-ID candidates;
- every `批准_` and `审核备注` cell blank;
- zero formula cells;
- `Asset`, `AssetImportBatch`, and `AssetImportIssue` counts unchanged at `(0, 0, 0)`.

## Verification at handoff

- Full Django suite: 199 tests passed.
- Django system check: no issues.
- Migration drift: `No changes detected`.
- `git diff --check`: passed.
- `./scripts/codex-check`: passed.
- Independent Task 4 review: approved with no findings.
- Final branch review found one output-path race; commit `c90a82c` fixed it, and scoped re-review approved the fix.
- The artifact was regenerated using `c90a82c`; all sheet cell values were identical to the previously reviewed artifact.

## Next bounded task

Obtain equipment-engineer review of `artifacts/generated/TE_TPM_Database-remediation.xlsx`:

1. resolve all 22 duplicate-ID groups without automatic canonical selection;
2. approve criticality, named personal owner, production line/process, and the other confirmed fields for all 70 candidates;
3. record review notes where evidence or a decision is required;
4. return the reviewed workbook as the input to a separately designed and approved controlled transformation/import slice.

Completion means every required approval field has an attributable business decision and every duplicate group has an explicit resolution. Reviewing the workbook does not itself authorize import.

## Guardrails and open gates

- Treat both the source workbook and the generated workbook as review inputs, not import files.
- Preserve the distinction between duplicate source rows and distinct assets: the provisional pilot candidate scope is 70 unique IDs, not 100 rows or an inferred 80 devices.
- Keep database writes at zero until a separate controlled-import plan is explicitly approved.
- Task 5 identity and platform/operations inputs remain tentative/deferred.
- Production runtime, dependency sourcing, identity, network/TLS, security, capacity, monitoring, backup/recovery, and MES mappings remain unapproved.
- Do not infer missing risk weights, thresholds, timings, owners, production lines, processes, or other business values.
- Do not push, merge, or open a PR without fresh user authorization.
