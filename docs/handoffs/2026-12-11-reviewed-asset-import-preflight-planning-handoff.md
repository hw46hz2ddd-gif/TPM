# Reviewed asset import preflight planning handoff

Use this handoff to resume Task 9 after the 70-asset business review and before implementation of the read-only reviewed-workbook preflight.

## Resume point

- Repository worktree: `/Users/louiswang/.codex/worktrees/task9-approved-preflight/TPM`
- Branch: `codex/task9-approved-remediation-preflight`
- Base: `origin/main` at `e1bcf90c402920553d719fa2b6b440ea294fac6a` (PR #10 merge)
- Design commit: `efd7e5b` (`docs: design reviewed asset import preflight`)
- Plan commit: `af4f351` (`docs: plan reviewed asset import preflight`)
- Worktree state at handoff: clean
- The worktree is attached to the current Codex chat.

Read `AGENTS.md`, `CONTEXT.md`, and `STATUS.md` before changing code. Then read:

1. [Reviewed asset import preflight design](../superpowers/specs/2026-12-11-reviewed-asset-import-preflight-design.md)
2. [Reviewed asset import preflight implementation plan](../superpowers/plans/2026-12-11-reviewed-asset-import-preflight.md)
3. [Task 9 remediation workbook handoff](2026-12-07-task-9-remediation-workbook-handoff.md)

The design is approved. Product implementation has not started.

## Approved outcome

The user selected approach A: validate the pristine remediation workbook against the reviewed copy, normalize the approved rows into the current equipment-register schema, and produce an auditable preflight workbook. This slice remains read-only with respect to the database.

The successful output has four sheets:

1. `导入预览` — the existing nine-column asset-import projection;
2. `完整批准资产` — all approved fields, notes, provenance, and unsupported current-model fields;
3. `预检摘要` — hashes, counts, status, exceptions, and the explicit no-import statement;
4. `预检问题` — bounded blocking issues and accepted exceptions.

A blocked result installs a report with a header-only `导入预览` and returns a non-zero command outcome. Unsafe workbooks create no output. Existing outputs are preserved.

## Scope boundaries

- Keep `Asset`, `AssetImportBatch`, `AssetImportIssue`, and all other database tables unchanged.
- Keep the current `Asset` model, migrations, existing importer behavior, pages, APIs, and permissions unchanged.
- Preserve criticality, serial number, description, model mark, parent hierarchy, notes, and provenance even though the current model cannot store all of them.
- Real inputs and generated outputs remain git-ignored.
- A later database import, model expansion, push, PR, or merge requires separate user authorization.
- Per-asset maintenance plans, checklist applicability, factory calendar, production identity/operations settings, and MES remain outside this slice.

## Approved real-workbook controls

Pristine remediation input:

- Local path: `/Users/louiswang/Library/CloudStorage/坚果云-louiswongwzl@163.com/我的坚果云/TE_TPM_Database-remediation.xlsx`
- SHA-256: `5038fe2810f2fd212e55f355d9a5d471f4313302d3f089162108024171fd9332`

Reviewed input:

- Local path: `/Users/louiswang/Maintenance/outputs/01a262a8-3944-74d3-ac37-d1b2c666c756/TE_TPM_Database-remediation-reviewed.xlsx`
- SHA-256: `5a9ad198d4eeed63ca79cdef5aac7a1eb6f654551b5aba5b2552f36a86762d36`

Expected controls:

- 70 approved assets;
- 22 explicitly resolved duplicate-ID groups;
- criticality A=31, B=39, C=0;
- 70 intentionally blank parent IDs;
- two blank serial numbers with static review notes;
- source-evidence columns unchanged;
- zero formulas;
- zero database writes.

Do not commit either workbook. Recheck both hashes immediately before real-data verification.

## Plan structure

The approved plan contains five tasks:

1. paired-workbook provenance and immutable result types;
2. approval validation, exceptions, parent graph, and current-model projection;
3. successful/blocked four-sheet preview rendering;
4. atomic management command and shared exclusive-output helper;
5. real 70-asset verification, status update, and delivery handoff.

Each code task starts with a failing test and ends with focused plus regression verification and a commit. The plan's five Review Focus cases are mandatory tests, not optional review suggestions.

## Execution decision still open

The user approved the design but invoked `/handoff` before selecting an execution method.

- Recommended: **Native**, using `superpowers:executing-plans`, because the five tasks share tight interfaces and the current subagent quota was exhausted when the design's builder check was attempted.
- Alternative: **Subagent-driven**, using `superpowers:subagent-driven-development`, after confirming subagent capacity is available.

If the user has not supplied a choice when work resumes, ask for exactly this decision before implementation. If they say `Native`, `继续`, or otherwise explicitly direct inline execution, use the existing worktree and plan; do not create another worktree.

The attempted independent builder check failed before reading the design because the account reported a usage limit. A structured self-check found no important unanswered implementation question. This is not a substitute for the plan's required final whole-branch review.

## Baseline verification

The new worktree initially created a base-only `.venv`; the first suite run reported seven import errors because the locked `equipment-register` optional dependencies were not installed. This was setup state, not a code failure.

After running:

```bash
uv sync --python 3.12 --extra equipment-register
```

the baseline passed:

- Full Django suite: 217 tests passed.
- Django system check during the suite: no issues.
- `./scripts/codex-check`: passed after the design and again after the plan.
- `git diff --check`: passed for both documentation commits.
- No migration or product-code change exists on the branch.

## Resume steps

1. Confirm the execution method if the user has not already selected it. Completion: one of Native or Subagent-driven is explicit.
2. Load the corresponding Superpowers execution skill and its required TDD/verification skills. Completion: the executor follows the committed plan, not a reconstructed summary.
3. Use the plan-owned SDD workspace and ledger; trust ledger completion lines after any context compaction. Completion: the ledger names the exact plan path.
4. Start Task 1 with its named failing test and observe the expected RED result before writing production code. Completion: the focused test fails because the reviewed preflight module does not exist.
5. Continue all five tasks without pausing between ordinary task boundaries. Stop only for destructive/external actions, security-sensitive work, or a broken plan requiring a new product decision.
6. Run the plan's real-workbook controls and full completion verification. Completion: the ignored preview matches every expected control and database counts remain unchanged.
7. Perform the required whole-branch review. Pushing, opening a PR, or merging remains a separate user decision.

## Completion criteria

Implementation is complete only when:

- all five task completion contracts and tests pass;
- the real reviewed pair produces the exact approved controls;
- the generated output is ignored and contains no formulas;
- the full Django suite, system check, migration drift check, `git diff --check`, and `./scripts/codex-check` pass;
- a fresh whole-branch review has no open Critical or Important finding;
- the final handoff states that no database import occurred and identifies the remaining model/import decision.
