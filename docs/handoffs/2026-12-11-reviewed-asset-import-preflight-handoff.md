# Reviewed asset import preflight handoff

Use this handoff after the read-only reviewed-workbook preflight implementation and before any model expansion or database import.

## Delivered outcome

The approved 70-asset reviewed remediation workbook now passes a paired-workbook preflight against the pristine remediation workbook. The implementation:

- safely opens both `.xlsx` inputs and hashes their exact bytes;
- compares `资产确认!A:P` and all of `重复冲突明细` cell-for-cell, including stored value types, formula types, row order, missing rows, and extra rows;
- validates required approvals, casefolded ID uniqueness, A/B/C criticality, commissioning-year semantics, duplicate notes, blank-serial exceptions, parent references/cycles, formulas, and text limits;
- preserves all approved fields, notes, source row provenance, normalized IDs, and current-model gaps in an immutable result;
- renders successful and blocked four-sheet workbooks with literal values only;
- installs outputs atomically and exclusively without replacing existing files;
- performs no ORM query and does not create or modify any database row.

The output is a preview and audit artifact. It is not an authorized database import.

## Repository state

- Worktree: `/Users/louiswang/.codex/worktrees/task9-approved-preflight/TPM`
- Branch: `codex/task9-approved-remediation-preflight`
- Base: `e1bcf90c402920553d719fa2b6b440ea294fac6a`
- Planning/design commits: `efd7e5b`, `af4f351`, `8c4db68`
- Task 1: `d408cdd` — paired-workbook evidence comparison and immutable contracts
- Task 2: `5fa1659` — approval validation and current-model projection
- Task 3: `0de373d` — successful/blocked four-sheet renderer
- Task 4: `79c12f0` — shared exclusive writer and atomic management command
- Task 5 documentation: this handoff and `STATUS.md` update are committed together after completion verification

No push, pull request, merge, model migration, or database import was performed.

## Authorized real inputs

Pristine remediation workbook:

- Path: `/Users/louiswang/Library/CloudStorage/坚果云-louiswongwzl@163.com/我的坚果云/TE_TPM_Database-remediation.xlsx`
- SHA-256: `5038fe2810f2fd212e55f355d9a5d471f4313302d3f089162108024171fd9332`

Reviewed workbook:

- Path: `/Users/louiswang/Maintenance/outputs/01a262a8-3944-74d3-ac37-d1b2c666c756/TE_TPM_Database-remediation-reviewed.xlsx`
- SHA-256: `5a9ad198d4eeed63ca79cdef5aac7a1eb6f654551b5aba5b2552f36a86762d36`

Both hashes were recalculated immediately before the real command and matched the approved controls exactly.

## Generated local artifact

- Ignored path: `artifacts/generated/TE_TPM_Database-import-preview.xlsx`
- SHA-256: `d56ecbc313ff754a07a72a5b0ab65ebea1e2a7781b9afd695805b8026eebb7e5`
- Git status: ignored by `/artifacts/generated/`; never staged or committed
- Sheets: `导入预览`, `完整批准资产`, `预检摘要`, `预检问题`

Reopening the saved artifact proved:

- 70 rows in `导入预览` and 70 rows in `完整批准资产`;
- 22 explicitly resolved duplicate-ID groups;
- criticality A=31, B=39, C=0;
- 70 intentionally blank parent IDs;
- two accepted blank-serial exceptions with static review notes;
- zero blocking issues;
- zero formula cells;
- exact pristine and reviewed input hashes in `预检摘要`;
- explicit `未执行数据库导入` status.

## Database boundary evidence

The service, renderer, and command tests assert zero queries and unchanged `Asset`, `AssetImportBatch`, and `AssetImportIssue` counts. The real command was run with `config.test_settings`, whose in-memory database had no schema; any ORM access would have failed, but the command completed and generated the verified artifact.

The local PostgreSQL development service at `127.0.0.1:5432` was not running, so persistent development-database before/after counts could not be read. The attempted count failed with connection refused before the real command. This environment limitation does not authorize substituting an import: no database import command exists in this slice, and none was run.

## Commands and observed results

Input hash verification:

```bash
shasum -a 256 PRISTINE_REMEDIATION REVIEWED_REMEDIATION
```

Result: both hashes matched the authorized values above.

Real preview command:

```bash
env DEBUG=true uv run python manage.py build_reviewed_asset_import_preview \
  PRISTINE_REMEDIATION REVIEWED_REMEDIATION \
  artifacts/generated/TE_TPM_Database-import-preview.xlsx \
  --settings=config.test_settings
```

Result: `Created import preview:` with the absolute ignored output path. The first attempt safely failed before output because `artifacts/generated/` did not exist; the ignored directory was created and the same authorized command then succeeded.

Bounded reopen verification printed:

```text
{'preview_rows': 70, 'full_rows': 70, 'issues': 0, 'criticality': [31, 39, 0], 'blank_parents': 70, 'serial_exceptions': 2, 'formulas': 0, 'sha256': 'd56ecbc313ff754a07a72a5b0ab65ebea1e2a7781b9afd695805b8026eebb7e5'}
```

Completion verification:

- full Django suite: 252 tests passed;
- Django system check: no issues (`0 silenced`);
- migration drift: `No changes detected`;
- `git diff --check`: passed;
- `./scripts/codex-check`: passed.

The required fresh whole-branch review initially found Important gaps around pristine-role validation, supplementary evidence columns, workbook-link/formula/lazy-read safety, formula-object rendering, serialized projection uniqueness/length, exact approval-value preservation, sparse rows, blocked-report controls, and command-level zero-query evidence. One TDD fix pass added regressions for each and the full suite and real 70-asset verification were rerun. No Critical or Important finding remains open from that review; deferred Minor findings are listed in the execution ledger and final delivery summary.

## Current-model gaps preserved in the preview

The current `Asset` model cannot store every approved value. The preview preserves, but does not persist:

- criticality;
- serial number;
- description;
- model mark;
- parent asset hierarchy;
- review notes and source provenance.

The exact approved commissioning value is also retained alongside the normalized import year. A later design must decide whether to expand the model before import or explicitly account for each unsupported field without silent loss.

## Next decision

Choose and approve one bounded follow-up:

1. expand the `Asset` model and migrations to preserve the full approved record, then design a controlled import; or
2. design a controlled import against the current model with an explicit, reviewed disposition for every unsupported approved field.

Either route requires a separate user-approved design and implementation plan. Do not feed the preview into the current importer, create database rows, push, open a pull request, or merge based on this handoff alone.
