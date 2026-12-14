# Asset Full-Fidelity Model Handoff

**Date:** 2026-12-13  
**Branch:** `codex/task9-approved-remediation-preflight`  
**Implementation base:** `451838f` (PR #11 merged on `main`)  
**Current implementation head before this documentation commit:** `e33fabd`

## Delivered outcome

The database and ORM can now preserve every approved asset field without importing any reviewed workbook row. Migration `assets.0003_asset_full_fidelity` adds optional parent, serial number, A/B/C criticality, full commissioning value, description and independent model mark fields. Existing assets receive only empty-string or `NULL` structural defaults; the migration has no data backfill and never infers `commissioning_value` from `commissioning_year`.

Each asset may have one `AssetApprovalSnapshot` containing the pristine/reviewed workbook SHA-256 values, review and source row numbers, duplicate provenance, exact Version 1 tagged approved literals, normalized review note and creation time. The Version 1 payload pins all 15 approved headers and preserves blank, string, integer, boolean, decimal, date and datetime types without silently stringifying unsupported values.

Application ORM paths enforce append-only evidence: instance and QuerySet update/delete, `bulk_update`, `update_or_create`, and conflict-ignore/update bulk writes raise `ValidationError`. Existing-record `get_or_create` remains safe, and plain `bulk_create` is reserved for a future fully validating import service. This is application-level protection and does not claim to prevent privileged SQL changes.

## Model and validation boundaries

- `Asset.parent` uses `PROTECT`; database constraints reject direct self-parenting, and bounded model validation rejects multi-level cycles, including a pre-existing legacy cycle.
- `serial_number` permits blank, duplicate and case-variant values and has no uniqueness constraint.
- `criticality` permits only `""`, `A`, `B` and `C`; empty means unrecorded.
- `commissioning_year` remains required and positive. `commissioning_value` is independent and empty for existing rows.
- Snapshot hashes must be exactly 64 lowercase hexadecimal characters; source rows must be a non-empty, strictly increasing list of positive non-boolean integers.
- Approved Asset ID must match `asset_code_key` after `strip().casefold()`. The stored review note must match the trimmed approved review-note literal.
- Database constraints pin snapshot schema version 1 and a positive review row number.
- Deployment is not mixed-writer compatible: drain and stop all `assets.0002` writers before applying `assets.0003`, then deploy/restart all processes with the new code before resuming asset writes. The five new non-null scalar columns deliberately retain no database defaults, so an old process cannot insert a post-migration asset.

## Commits and files

- `03bb512` — approved full-fidelity model design.
- `24aafe5` — five-task TDD implementation plan.
- `10398fe` — schema, migration and no-backfill migration proof.
- `e0e5ea0` — commissioning normalization and parent-cycle validation.
- `cdea1ea` — Version 1 evidence serialization and snapshot validation.
- `e33fabd` — append-only ORM protections.

Implementation changes are in `apps/assets/models.py`, `apps/assets/migrations/0003_asset_full_fidelity.py`, `apps/assets/services/asset_approval_evidence.py`, the asset/model/migration/evidence/snapshot tests, and the migration-state adjustment in `apps/workorders/tests/test_migrations.py`. The data dictionary, status, backlog and this handoff record the delivered contract.

## Verification evidence

- SQLite after the whole-branch review fix pass: `env DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 1` — **293 tests passed in 1.679s**.
- PostgreSQL 16.15 after the fix pass: production settings against disposable `127.0.0.1:55442` — **293 tests passed in 2.550s**, including named database-constraint tests.
- `env DEBUG=true uv run python manage.py check --settings=config.test_settings` — no issues.
- `env DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings` — `No changes detected`.
- `git diff --check` — passed.
- `./scripts/codex-check` — passed.
- The PostgreSQL test database was destroyed; the server was stopped, port `55442` was released, and `/private/tmp/tpm-asset-fix-pg.PIZe9U` was removed.

## Explicit no-import boundary

No real workbook was opened during this model implementation. The preview command and all import commands were not run. No business `Asset` or `AssetApprovalSnapshot` was created outside isolated test databases, and none of the 70 reviewed workbook rows has been imported.

The merged PR #11 preview, pristine workbook, reviewed workbook and their hashes remain source evidence only. Model readiness is not import authorization.

## Remaining work and next decision

The next Task 9 slice must separately design and obtain approval for a controlled conversion/import service. It should atomically map all 70 reviewed records into `Asset` plus matching `AssetApprovalSnapshot` rows, validate parent references and exact evidence, pin input hashes, reject partial writes, and produce before/after counts and audit evidence. Do not run that import until its design and execution are explicitly approved.

Task 5 identity/platform inputs, Task 12 authoritative catalog, maintenance and inspection applicability, factory calendar, Task 19 surfaces, production readiness and MES remain pending. This delivery does not change those boundaries.

The pre-existing untracked `docs/handoffs/2026-12-11-task-9-pr-11-merged-handoff.md` is user-owned and was intentionally preserved without modification or inclusion.
