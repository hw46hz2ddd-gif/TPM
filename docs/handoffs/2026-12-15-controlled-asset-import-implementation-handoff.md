# Controlled Asset Import Implementation Handoff

- **Date:** 2026-12-15
- **Repository:** `hw46hz2ddd-gif/TPM`
- **Branch:** `codex/task9-controlled-import-design`
- **Base:** `origin/main` at the PR #12 merged baseline
- **Design:** `docs/superpowers/specs/2026-12-14-controlled-asset-import-design.md`
- **Plan:** `docs/superpowers/plans/2026-12-14-controlled-asset-import.md`

## Outcome

The approved implementation slice is complete. It adds a deterministic reviewed-asset plan, a PostgreSQL-only atomic apply path, an append-only `AssetApprovalImportRun`, protected snapshot-to-run provenance and a metadata-only receipt. The implementation does not itself authorize processing the real workbook pair or writing the 70 reviewed assets.

Implementation commits before this handoff are `5392c00` (run model/migration), `502a618` (deterministic plan), `3057805` (live conflicts), `e192cee` (private plan command), `a338af1` (atomic apply) and `081fcb2` (apply/receipt commands). The design and execution plan are `1a23f00` and `3e75179`.

## Schema and trust boundaries

- `assets.0004_controlled_asset_import` creates `AssetApprovalImportRun` and adds nullable, protected `AssetApprovalSnapshot.import_run`. The nullable relation preserves pre-migration rows; the controlled service always links newly created snapshots to its committed run.
- Run records store only hashes, counts, environment/database identity, authorization/backup/software references and timestamps. Model/manager guards reject ordinary ORM mutation and deletion; privileged SQL remains outside this application boundary.
- Manifest and plan parsers accept strict canonical JSON shapes. The plan digest covers every executable row and summary field. Asset UUIDs derive deterministically from the reviewed hash and normalized asset ID.
- Plan generation is read-only for business tables. It recomputes workbook preflight, checks live normalized-code collisions, parent resolution/cycles, prior run/hash use, environment/database identity and before counts. Blocked plans remain reviewable but cannot be applied.
- Apply requires production-style settings (`DEBUG=false`), PostgreSQL, an exact confirmed digest and nonblank authorization, backup and software references. It replans under a transaction after taking run/snapshot/asset table locks in fixed order, then creates assets, snapshots and the run or rolls everything back.
- Plan and receipt outputs use exclusive creation with mode `0600`. Console output contains only paths, state, digests, counts and run IDs; it does not print approved row values or evidence notes.

## Operator interfaces

The commands are intentionally documented with placeholders only; no real path, secret or digest is committed:

```text
python manage.py plan_reviewed_asset_import <pristine.xlsx> <reviewed.xlsx> <manifest.json> <private-plan.json>
python manage.py apply_reviewed_asset_import <pristine.xlsx> <reviewed.xlsx> <manifest.json> <private-plan.json> --confirm-plan-digest <sha256> --authorization-reference <reference> --backup-reference <reference> --software-revision <revision>
python manage.py export_reviewed_asset_import_receipt <run-uuid> <private-receipt.json>
```

Do not place a real manifest, plan, receipt, workbook path or approved row data in Git.

## Verification

- SQLite test settings: **341/341 tests passed** in 2.132s; five PostgreSQL-only tests skipped; system check reported no issues.
- Disposable PostgreSQL 16.15 with production-style settings: **341/341 tests passed** in 3.766s; one SQLite-only guard test skipped; system check reported no issues.
- PostgreSQL integration covers a real management-command commit using generated synthetic workbooks, concurrent attempts of the same plan (exactly one commit) and an unrelated writer that waits for the import lock and then succeeds.
- Earlier checks in this branch also reported migration drift `No changes detected`; final branch gates and whole-branch review are recorded in the branch completion report.

All import-path verification used generated synthetic workbook pairs and disposable test databases. No real workbook was opened, no persistent business database was queried or changed, and no real manifest, plan or receipt was produced. None of the 70 reviewed assets has been imported.

## Required next authorization gates

1. Review and merge this implementation branch.
2. **Stage B — real read-only plan generation:** requires an explicit approval naming the real workbook pair and target database. This stage may run only the plan command and may create only a private, non-Git plan artifact.
3. Independently review the resulting plan, conflicts, digest, environment/database identity and before counts. A blocked plan ends the workflow.
4. **Stage C — write execution:** requires a second explicit approval naming the exact executable plan digest, target environment/database, authorization reference and backup reference. Only then may the apply command run.
5. Export and retain the receipt outside Git, verify before/after counts and preserve the approved backup/recovery evidence.

A bare “continue” request is not Stage B or Stage C authorization.

## Remaining project work

Task 5 production identity/platform inputs, factory PostgreSQL compatibility, permissions, broader audit, maintenance/checklist applicability, factory calendar, deployment acceptance and MES inputs remain separate work. The real asset import remains pending the two explicit authorization gates above.
