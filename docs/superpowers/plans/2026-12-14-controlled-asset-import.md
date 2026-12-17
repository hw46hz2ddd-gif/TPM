# Controlled Reviewed-Asset Import Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a create-only, reviewable and atomic path that can later install the approved reviewed-asset batch as full-fidelity `Asset` rows with matching Version 1 approval snapshots, without executing the real import during implementation.

**Architecture:** Reuse the paired-workbook preflight, transform its immutable approvals into a deterministic canonical plan, and keep live database findings outside the content digest. A PostgreSQL-only apply service revalidates the artifact and environment, serializes writers with fixed-order table locks, then creates assets, one append-only run and linked snapshots in one transaction. Separate plan, apply and receipt commands prevent read-only readiness work from accidentally writing.

**Tech Stack:** Python 3.12, Django 5.2 LTS, PostgreSQL 16, SQLite test settings, psycopg 3, openpyxl 3.1, uv

**Spec:** `docs/superpowers/specs/2026-12-14-controlled-asset-import-design.md`

## Global Constraints

- Do not open either real reviewed workbook during implementation or verification; use synthetic workbook pairs only.
- Do not create, change or delete business asset rows outside disposable test databases.
- Use create-only semantics: any approved normalized Asset ID overlap blocks the whole batch, including an exact field match.
- Never update/reconcile existing assets, attach evidence to existing assets, reuse the classic importer, or add force/overwrite/resume/update options.
- Allow unrelated existing assets and snapshots; planned parents may reference only another asset in the same plan.
- Keep the exact real hashes/counts in a separately supplied execution manifest, never generic service constants or committed test fixtures.
- Keep plan/receipt artifacts outside Git, create them exclusively with mode `0600`, and do not print full rows, notes or credentials.
- Apply only with `DEBUG=false`, PostgreSQL, the required migration, matching environment/database identifiers, a confirmed digest, and nonblank external authorization/backup/software references.
- Treat authorization and backup references as opaque external evidence; do not claim to authenticate their authors or prove recoverability.
- A blocked artifact is permanently non-applicable; clearing a blocker requires a newly generated executable artifact and fresh execution approval.
- Keep current runtime/dependency versions, public pages, QR payloads, classic import behavior, work orders and metrics unchanged.
- Implementation completion does not authorize Stage B real planning or Stage C apply.

## Review Focus

- Malformed or ambiguous manifest/artifact JSON must fail closed without coercion, ignored keys or partial output; `test_manifest_and_plan_parsers_reject_noncanonical_shapes` pins this in Task 2.
- Unicode/case variants and parent graphs must produce deterministic identities without collision, recursion or order dependence; `test_payload_is_stable_across_input_order_and_rejects_bad_parent_graphs` pins this in Task 2.
- A stale or tampered plan, a cleared formerly blocked plan, or a wrong target environment must never become applicable by editing an artifact; `test_planner_blocks_stale_tampered_blocked_and_wrong_target_artifacts` pins this in Task 3.
- Failure after any asset, run or snapshot write must roll back the complete set; `test_apply_rolls_back_at_each_write_boundary` pins this in Task 5.
- Concurrent same-plan attempts must produce exactly one complete run and one explicit replay failure, while unrelated writers wait and remain valid; `test_concurrent_same_plan_serializes_to_one_commit` pins this in Task 7.

---

## File Structure

- Modify `config/settings.py`: expose the non-secret `TPM_ENVIRONMENT_ID` setting used only by controlled planning/apply checks.
- Modify `apps/assets/models.py`: add the append-only `AssetApprovalImportRun` and nullable protected snapshot relation.
- Create `apps/assets/migrations/0004_controlled_asset_import.py`: add the run and relation with no data migration.
- Create `apps/assets/services/controlled_asset_import_plan.py`: strict manifest/artifact types, canonical JSON, deterministic mapping, conflict scan and read-only plan.
- Create `apps/assets/services/controlled_asset_import_apply.py`: PostgreSQL gates, fixed-order locks and atomic create-only apply.
- Create `apps/assets/services/controlled_asset_import_receipt.py`: canonical read-only success receipt.
- Create `apps/assets/management/private_outputs.py`: exclusive atomic `0600` JSON artifact installation.
- Create three commands: `plan_reviewed_asset_import.py`, `apply_reviewed_asset_import.py`, and `export_reviewed_asset_import_receipt.py`.
- Create focused model, planning, command, apply, receipt and PostgreSQL concurrency tests under `apps/assets/tests/`.
- Update the data dictionary, `STATUS.md`, backlog and implementation handoff only after all product checks pass.

### Task 1: Add append-only import-run storage without touching existing rows

**Files:**
- Modify: `config/settings.py`
- Modify: `apps/assets/models.py`
- Create: `apps/assets/migrations/0004_controlled_asset_import.py`
- Create: `apps/assets/tests/test_asset_approval_import_run.py`
- Modify: `apps/assets/tests/test_migrations.py`

**Interfaces:**
- Produces `settings.TPM_ENVIRONMENT_ID: str`, defaulting to a trimmed empty string.
- Produces `AssetApprovalImportRun`, `AssetApprovalImportRunQuerySet`, and its immutable default/base manager.
- `AssetApprovalImportRun` fields are `id`, `schema_version`, `plan_digest`, `pristine_sha256`, `reviewed_sha256`, `approval_schema_version`, `authorization_reference`, `backup_reference`, `software_revision`, `environment_id`, `database_name`, `asset_count_before`, `asset_count_after`, `snapshot_count_before`, `snapshot_count_after`, `created_asset_count`, `created_snapshot_count`, `approval_count`, `duplicate_group_count`, `criticality_a_count`, `criticality_b_count`, `criticality_c_count`, `blank_parent_count`, `blank_serial_count`, `ordered_asset_id_digest`, and `created_at`.
- Adds nullable `AssetApprovalSnapshot.import_run` with `on_delete=PROTECT` and `related_name="approval_snapshots"`.
- Produces schema-only migration `assets.0004_controlled_asset_import` with no `RunPython` and no business rows.

- [ ] **Step 1: Write failing model-shape and constraint tests**

Add tests that pin the run UUID primary key; schema versions fixed at `1`; unique lowercase 64-hex `plan_digest`; unique pristine/reviewed hash pair; nonblank environment/database/authorization/backup/software strings; before/after and created/control counts; ordered-ID digest; database-created timestamp; protected snapshot relation; and checks that each after count equals before plus created count, created asset/snapshot counts equal approval count, and A+B+C equals approval count.

- [ ] **Step 2: Run the focused tests to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_asset_approval_import_run --settings=config.test_settings --verbosity 2`

Expected: FAIL because the model and relation do not exist.

- [ ] **Step 3: Add the model, manager, setting and named constraints**

Keep the run insert-only: reject second instance saves, instance/queryset deletes, queryset updates, every `bulk_create`, `bulk_update`, and `update_or_create`. Permit plain initial `save()`/`create()` only after `full_clean()`. Validate both hashes/digests as lowercase 64-hex, trim-but-do-not-interpret opaque references, and add named database checks for nonblank required references and count equalities.

- [ ] **Step 4: Generate and inspect the migration**

Run: `env DEBUG=true uv run python manage.py makemigrations assets --name controlled_asset_import --settings=config.test_settings`

Expected: only `0004_controlled_asset_import.py`; it creates the run, adds the nullable protected relation and named constraints, and contains no data operation.

- [ ] **Step 5: Write the no-backfill migration test**

Extend the migration test from `assets.0003_asset_full_fidelity` to `assets.0004_controlled_asset_import`. Create a historical asset/snapshot before migration and assert after migration that values are unchanged, `import_run_id` is `NULL`, and the run table is empty.

- [ ] **Step 6: Write append-only ORM tests**

Cover instance/queryset/bulk mutation rejection, protected deletion in both directions, safe reads, and database constraint failures.

- [ ] **Step 7: Run Task 1 tests to verify GREEN**

```bash
env DEBUG=true uv run python manage.py test apps.assets.tests.test_asset_approval_import_run apps.assets.tests.test_migrations --settings=config.test_settings --verbosity 1
env DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings
```

Expected: PASS and `No changes detected`.

- [ ] **Step 8: Commit Task 1**

```bash
git add config/settings.py apps/assets/models.py apps/assets/migrations/0004_controlled_asset_import.py apps/assets/tests/test_asset_approval_import_run.py apps/assets/tests/test_migrations.py
git commit -m "feat: add controlled asset import audit model"
```

### Task 2: Build strict deterministic plan content from approved rows

**Files:**
- Create: `apps/assets/services/controlled_asset_import_plan.py`
- Create: `apps/assets/tests/test_controlled_asset_import_plan.py`

**Interfaces:**
- Produces frozen `ControlledAssetImportManifest`, `ControlledAssetPlanRow`, `ControlledAssetImportConflict`, and `ControlledAssetImportPlan` dataclasses.
- `ControlledAssetImportPlan` fields are `schema_version`, `manifest`, `rows`, `asset_count_before`, `snapshot_count_before`, `conflicts`, `ordered_asset_id_digest`, `canonical_plan_digest`, and `executable`; each `ControlledAssetPlanRow` contains the deterministic asset UUID/key, every mapped `Asset` value, parent UUID, and complete snapshot metadata/payload.
- Produces `parse_controlled_asset_import_manifest(content: bytes) -> ControlledAssetImportManifest` and `parse_controlled_asset_import_plan(content: bytes) -> ControlledAssetImportPlan`.
- Produces `build_controlled_asset_import_payload(preflight: ReviewedAssetPreflight, manifest: ControlledAssetImportManifest) -> tuple[ControlledAssetPlanRow, ...]`.
- Produces `canonical_json_bytes(value: object) -> bytes` and `serialize_controlled_asset_import_plan(plan: ControlledAssetImportPlan) -> bytes`.
- Uses planner/manifest schema version `1` and fixed UUID namespace `4e572119-7a15-5fcb-8911-52ed20c7a88f`; each asset UUID is `uuid5(namespace, f"v1:{reviewed_sha256}:{asset_code_key}")`.

- [ ] **Step 1: Write failing strict-parser tests**

Pin the manifest keys: `schema_version`, both hashes, `approval_count`, `duplicate_group_count`, `criticality_counts` containing exactly A/B/C, `blank_parent_count`, `blank_serial_count`, `environment_id`, and `database_name`. Add `test_manifest_and_plan_parsers_reject_noncanonical_shapes` covering unknown/missing keys, booleans as integers, negative counts, uppercase/short hashes, blank target identifiers, duplicate JSON keys, invalid UTF-8, NaN and trailing data.

- [ ] **Step 2: Run parser tests to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_controlled_asset_import_plan.ControlledAssetImportArtifactTests --settings=config.test_settings --verbosity 2`

Expected: FAIL because the module does not exist.

- [ ] **Step 3: Implement strict JSON parsing and canonical bytes**

Decode UTF-8 strictly, reject duplicate object keys with `object_pairs_hook`, require exact key/type sets, and serialize with `sort_keys=True`, `ensure_ascii=False`, `allow_nan=False`, and separators `(",", ":")`. Never coerce strings/numbers/booleans.

- [ ] **Step 4: Write failing mapping, evidence and graph tests**

Using constructed synthetic `ReviewedAssetPreflight` values, assert every full `Asset` field, normalized commissioning value, tagged `serialize_approved_values` payload, review/source metadata, normalized key and parent UUID. Add `test_payload_is_stable_across_input_order_and_rejects_bad_parent_graphs` for duplicate normalized IDs, UUID collision, unknown/self parent, multi-level cycle and deterministic topological order.

- [ ] **Step 5: Implement deterministic mapping and digests**

Sort by normalized key with parents before children, validate the whole graph in memory, and produce the ordered-ID digest from the canonical JSON array of normalized keys. The canonical plan payload covers schema version, both hashes, controls, target environment/database and every mapped row/snapshot field; it excludes paths, timestamps, live counts/conflicts and authorization/backup references.

- [ ] **Step 6: Add digest/tamper round-trip tests**

Assert identical approved content in different input order gives identical UUIDs/digest, while any mapped value, evidence tag, hash, control, environment/database or planner version change changes the digest. Assert serialized plans round-trip exactly and any payload/digest mismatch is rejected.

- [ ] **Step 7: Run Task 2 tests to verify GREEN**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_controlled_asset_import_plan --settings=config.test_settings --verbosity 1`

Expected: PASS.

- [ ] **Step 8: Commit Task 2**

```bash
git add apps/assets/services/controlled_asset_import_plan.py apps/assets/tests/test_controlled_asset_import_plan.py
git commit -m "feat: build deterministic asset import plans"
```

### Task 3: Add the read-only database planner and conflict policy

**Files:**
- Modify: `apps/assets/services/controlled_asset_import_plan.py`
- Modify: `apps/assets/tests/test_controlled_asset_import_plan.py`

**Interfaces:**
- Produces `plan_controlled_asset_import(preflight: ReviewedAssetPreflight, manifest: ControlledAssetImportManifest, *, using: str = "default") -> ControlledAssetImportPlan`.
- Conflict codes are stable strings: `preflight_blocked`, `manifest_mismatch`, `database_vendor`, `migration_missing`, `environment_mismatch`, `database_name_mismatch`, `asset_id_overlap`, `asset_uuid_overlap`, `prior_plan`, `prior_hash_pair`, and `prior_snapshot`.
- `ControlledAssetImportPlan.executable` is true only with zero conflicts; blocked plans retain all findings and remain non-applicable after serialization.

- [ ] **Step 1: Write failing manifest/preflight mismatch tests**

Assert every hash/count/criticality/environment mismatch is reported together, all preflight issues appear as a blocking summary without approved row data in messages, and a blocked serialized artifact remains blocked after parse.

- [ ] **Step 2: Write failing database-conflict tests**

Cover zero overlap, one/many/exact-match overlaps, deterministic UUID overlap, prior plan digest, prior hash pair, same reviewed hash on an existing snapshot, and unrelated assets/snapshots. Assert all conflicts are collected and no model changes occur.

- [ ] **Step 3: Run planner tests to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_controlled_asset_import_plan.ControlledAssetImportDatabasePlanTests --settings=config.test_settings --verbosity 2`

Expected: FAIL because database planning is absent.

- [ ] **Step 4: Implement the read-only planner**

Use `.using(using)` on every query, record asset/snapshot baseline counts, and on PostgreSQL query `current_database()`. Check `MigrationRecorder` for `assets.0004_controlled_asset_import` before querying any new run/relation table so an undeployed schema becomes `migration_missing`, not an operational error. SQLite may exercise deterministic mapping but always receives `database_vendor`; it must never be marked executable.

- [ ] **Step 5: Add stale/tampered/target regression coverage**

Add `test_planner_blocks_stale_tampered_blocked_and_wrong_target_artifacts`: tampering fails parse; a previously blocked artifact stays blocked; live conflicts appearing after planning are found on replanning; and wrong configured environment/database blocks despite identical row content.

- [ ] **Step 6: Verify zero writes**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_controlled_asset_import_plan --settings=config.test_settings --verbosity 1`

Expected: PASS with query-count assertions showing reads only and unchanged model counts.

- [ ] **Step 7: Commit Task 3**

```bash
git add apps/assets/services/controlled_asset_import_plan.py apps/assets/tests/test_controlled_asset_import_plan.py
git commit -m "feat: detect controlled import conflicts"
```

### Task 4: Expose safe read-only plan generation

**Files:**
- Create: `apps/assets/management/private_outputs.py`
- Create: `apps/assets/management/commands/plan_reviewed_asset_import.py`
- Create: `apps/assets/tests/test_private_outputs.py`
- Create: `apps/assets/tests/test_plan_reviewed_asset_import_command.py`

**Interfaces:**
- Produces `write_exclusive_private_output(path: Path, content: bytes) -> None`, installing a complete mode-`0600` file without replacing an existing destination.
- Produces management command `plan_reviewed_asset_import PRISTINE REVIEWED MANIFEST PLAN`.
- The command writes both executable and blocked plans, returns nonzero for blocked plans, and performs no database mutation.

- [ ] **Step 1: Write failing private-output tests**

Cover exact bytes/mode, missing parent, existing destination, competing installation, interrupted partial write cleanup, restrictive temporary-file mode, and preservation of unrelated files.

- [ ] **Step 2: Run output tests to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_private_outputs --settings=config.test_settings --verbosity 2`

Expected: FAIL because the helper does not exist.

- [ ] **Step 3: Implement the private-output helper**

Use a same-directory temporary file, explicit `fchmod(0o600)`, flush/fsync, hard-link exclusive install, directory fsync where supported, and cleanup of only the owned temporary path.

- [ ] **Step 4: Run output tests to verify GREEN**

Run the Step 2 command. Expected: PASS.

- [ ] **Step 5: Write failing command tests with synthetic workbook pairs**

Cover successful artifact creation on a mocked-ready planner, blocked artifact creation plus `CommandError`, unsafe/missing workbooks, malformed manifest, existing output, read/write errors and zero database writes. Assert stdout/stderr omit rows, notes and workbook content.

- [ ] **Step 6: Run command tests to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_plan_reviewed_asset_import_command --settings=config.test_settings --verbosity 2`

Expected: FAIL because the command does not exist.

- [ ] **Step 7: Implement the command**

Resolve regular input files, read manifest strictly, call `preflight_reviewed_asset_workbook`, plan through the selected database alias, serialize once, and install exclusively. Report only output path, executable state, digest, counts and conflict codes.

- [ ] **Step 8: Run command tests to verify GREEN**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_private_outputs apps.assets.tests.test_plan_reviewed_asset_import_command --settings=config.test_settings --verbosity 1`

Expected: PASS.

- [ ] **Step 9: Commit Task 4**

```bash
git add apps/assets/management/private_outputs.py apps/assets/management/commands/plan_reviewed_asset_import.py apps/assets/tests/test_private_outputs.py apps/assets/tests/test_plan_reviewed_asset_import_command.py
git commit -m "feat: generate controlled asset import plans"
```

### Task 5: Apply one executable plan atomically on PostgreSQL

**Files:**
- Create: `apps/assets/services/controlled_asset_import_apply.py`
- Create: `apps/assets/tests/test_controlled_asset_import_apply.py`

**Interfaces:**
- Produces `ControlledAssetImportError(code: str, message: str)` with stable non-sensitive codes.
- Produces `apply_controlled_asset_import(*, preflight: ReviewedAssetPreflight, manifest: ControlledAssetImportManifest, supplied_plan: ControlledAssetImportPlan, confirmed_plan_digest: str, authorization_reference: str, backup_reference: str, software_revision: str, using: str = "default") -> AssetApprovalImportRun`.
- Uses `SHARE ROW EXCLUSIVE` locks in fixed order: import-run table, snapshot table, then asset table; all ORM operations use `using`.

- [ ] **Step 1: Write failing pre-transaction gate tests**

Assert rejection before writes for `DEBUG=true`, SQLite, missing migration, blank references, non-hex/mismatched digest, blocked supplied artifact, changed workbook/manifest payload, wrong `TPM_ENVIRONMENT_ID`, and wrong `current_database()`. The SQLite suite must prove the real apply path never bypasses its vendor guard.

- [ ] **Step 2: Run gate tests to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_controlled_asset_import_apply.ControlledAssetImportGateTests --settings=config.test_settings --verbosity 2`

Expected: FAIL because the apply service does not exist.

- [ ] **Step 3: Implement fail-closed gates and prevalidated objects**

Require exact artifact/rebuilt/confirmed digest equality and `supplied_plan.executable`. Before opening the write transaction, construct all assets/snapshots/run values, validate graph/evidence semantics in memory, set normalized keys explicitly because bulk creation bypasses `Asset.save()`, and use bounded batch size `100`.

- [ ] **Step 4: Write PostgreSQL atomic-success and rollback tests**

On PostgreSQL, assert exact full-field assets, parent UUIDs, hashes, tagged evidence, run link, immutable before/after counts and one run. Add `test_apply_rolls_back_at_each_write_boundary` by forcing failures after a partial asset batch, run insert, partial snapshot insert and final exact-set verification; after each, assert all three model sets equal their before state.

- [ ] **Step 5: Implement the locked transaction**

Within one `transaction.atomic(using=...)`: lock the three quoted tables in the fixed order; re-run all live conflicts; capture counts; insert assets topologically; insert the fully populated run once; bulk-insert linked snapshots; verify exact planned UUID/key/snapshot/run/hash sets and locked global counts; then return only after commit. Convert known failures to `ControlledAssetImportError` outside the rolled-back block and never continue after `IntegrityError`.

- [ ] **Step 6: Run apply tests on SQLite and disposable PostgreSQL**

SQLite command:

`env DEBUG=true uv run python manage.py test apps.assets.tests.test_controlled_asset_import_apply --settings=config.test_settings --verbosity 1`

Expected: guard tests PASS; PostgreSQL-only transaction tests are skipped.

PostgreSQL command after starting a disposable PostgreSQL 16 cluster:

`env DEBUG=false SECRET_KEY=test-only-secret ALLOWED_HOSTS=testserver,example.test ASSET_PUBLIC_ORIGIN=https://example.test TPM_ENVIRONMENT_ID=test DB_NAME=tpm_test DB_USER=tpm_test DB_PASSWORD=test DB_HOST=127.0.0.1 DB_PORT=<temporary-port> uv run python manage.py test apps.assets.tests.test_controlled_asset_import_apply --settings=config.settings --verbosity 1`

Expected: all gate, success and rollback tests PASS.

- [ ] **Step 7: Commit Task 5**

```bash
git add apps/assets/services/controlled_asset_import_apply.py apps/assets/tests/test_controlled_asset_import_apply.py
git commit -m "feat: apply reviewed assets atomically"
```

### Task 6: Add explicit apply and receipt commands

**Files:**
- Create: `apps/assets/services/controlled_asset_import_receipt.py`
- Create: `apps/assets/management/commands/apply_reviewed_asset_import.py`
- Create: `apps/assets/management/commands/export_reviewed_asset_import_receipt.py`
- Create: `apps/assets/tests/test_controlled_asset_import_receipt.py`
- Create: `apps/assets/tests/test_apply_reviewed_asset_import_command.py`
- Create: `apps/assets/tests/test_export_reviewed_asset_import_receipt_command.py`

**Interfaces:**
- Produces command `apply_reviewed_asset_import PRISTINE REVIEWED MANIFEST PLAN --confirm-plan-digest ... --confirm-artifact-tag ... --authorization-reference ... --backup-reference ... --software-revision ...` with no permissive flags. The separately confirmed HMAC tag authenticates the complete artifact envelope, including its conflict and executable state.
- Produces `build_controlled_asset_import_receipt(run_id: UUID, *, using: str = "default") -> bytes`.
- Produces command `export_reviewed_asset_import_receipt RUN_UUID OUTPUT` using the private exclusive writer.

- [ ] **Step 1: Write failing apply-command boundary tests**

Assert exact required arguments, strict regular-file parsing, recomputed preflight, no call to apply when an artifact is blocked/tampered or any reference is blank, normalized `CommandError` messages without row/note/credential leakage, and success output limited to run UUID/digest/created counts. Patch the service for SQLite command-shape tests; keep real success for Task 7 PostgreSQL coverage.

- [ ] **Step 2: Run command tests to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_apply_reviewed_asset_import_command --settings=config.test_settings --verbosity 2`

Expected: FAIL because the command does not exist.

- [ ] **Step 3: Implement the apply command**

Delegate all safety decisions to the service and expose no force/resume/update option.

- [ ] **Step 4: Run apply-command tests to verify GREEN**

Run the Step 2 command. Expected: PASS.

- [ ] **Step 5: Write failing deterministic receipt tests**

Pin exact receipt schema version `1`, run identifiers/timestamp/references, target identity, hashes/digests, before/after/created/control counts, ordered-ID digest and linked snapshot aggregate verification. Assert stable canonical bytes, unknown run rejection, inconsistent/corrupted linked evidence rejection and zero mutation.

- [ ] **Step 6: Run receipt tests to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_controlled_asset_import_receipt apps.assets.tests.test_export_reviewed_asset_import_receipt_command --settings=config.test_settings --verbosity 2`

Expected: FAIL because the builder and export command do not exist.

- [ ] **Step 7: Implement the receipt builder and export command**

Read the run plus linked snapshots, independently verify counts/hash pair/run relation, and serialize only audit metadata—not full approved values, asset rows or review notes. Export through `write_exclusive_private_output`; retrying a failed/missing receipt export never reruns import.

- [ ] **Step 8: Verify both command suites**

```bash
env DEBUG=true uv run python manage.py test apps.assets.tests.test_controlled_asset_import_receipt apps.assets.tests.test_apply_reviewed_asset_import_command apps.assets.tests.test_export_reviewed_asset_import_receipt_command --settings=config.test_settings --verbosity 1
```

Expected: PASS.

- [ ] **Step 9: Commit Task 6**

```bash
git add apps/assets/services/controlled_asset_import_receipt.py apps/assets/management/commands/apply_reviewed_asset_import.py apps/assets/management/commands/export_reviewed_asset_import_receipt.py apps/assets/tests/test_controlled_asset_import_receipt.py apps/assets/tests/test_apply_reviewed_asset_import_command.py apps/assets/tests/test_export_reviewed_asset_import_receipt_command.py
git commit -m "feat: expose controlled import execution receipts"
```

### Task 7: Prove PostgreSQL concurrency, run regressions and hand off without real execution

**Files:**
- Create: `apps/assets/tests/test_controlled_asset_import_postgresql.py`
- Modify: `docs/data-dictionary/2026-12-03-current-model-baseline.md`
- Modify: `STATUS.md`
- Modify: `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`
- Create: `docs/handoffs/2026-12-14-controlled-asset-import-implementation-handoff.md`

**Interfaces:**
- Produces PostgreSQL proof for fixed-order locking, replay rejection, unrelated-writer behavior and exact committed sets.
- Produces a durable handoff that keeps real Stage B plan generation and Stage C apply separately blocked pending explicit authorization.

- [ ] **Step 1: Write the PostgreSQL concurrency tests**

Using separate database connections/threads and transaction timeouts, add `test_concurrent_same_plan_serializes_to_one_commit`: one attempt commits exactly one run/N assets/N snapshots and the other returns `prior_plan`/`prior_hash_pair` with no duplicate rows. Add an unrelated writer test proving it waits behind the table lock, succeeds after commit, and is not attributed to the run.

- [ ] **Step 2: Run the focused PostgreSQL suite**

Start a disposable PostgreSQL 16 cluster on an unused loopback port and run:

`env DEBUG=false SECRET_KEY=test-only-secret ALLOWED_HOSTS=testserver,example.test ASSET_PUBLIC_ORIGIN=https://example.test TPM_ENVIRONMENT_ID=test DB_NAME=tpm_test DB_USER=tpm_test DB_PASSWORD=test DB_HOST=127.0.0.1 DB_PORT=<temporary-port> uv run python manage.py test apps.assets.tests.test_controlled_asset_import_apply apps.assets.tests.test_controlled_asset_import_postgresql apps.assets.tests.test_apply_reviewed_asset_import_command --settings=config.settings --verbosity 2`

Expected: PASS with no deadlock, exactly one controlled run, and deterministic replay failure.

- [ ] **Step 3: Run full SQLite verification**

```bash
env DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 1
env DEBUG=true uv run python manage.py check --settings=config.test_settings
env DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings
```

Expected: all tests PASS, system check reports zero issues, and migration drift says `No changes detected`.

- [ ] **Step 4: Run the complete PostgreSQL suite**

Against the same disposable cluster, run:

`env DEBUG=false SECRET_KEY=test-only-secret ALLOWED_HOSTS=testserver,example.test ASSET_PUBLIC_ORIGIN=https://example.test TPM_ENVIRONMENT_ID=test DB_NAME=tpm_test DB_USER=tpm_test DB_PASSWORD=test DB_HOST=127.0.0.1 DB_PORT=<temporary-port> uv run python manage.py test --settings=config.settings --verbosity 1`

Expected: all tests PASS, including database constraints and concurrency. Destroy the Django test database, stop the server, confirm the port is released, and remove only the recorded disposable cluster directory.

- [ ] **Step 5: Reconfirm the data boundary and perform whole-branch review**

Confirm no real workbook was opened, no preview/import command touched a persistent business database, and all created rows existed only in disposable test databases. Request a fresh most-capable whole-branch review; resolve every Critical/Important finding with focused RED/GREEN evidence and rerun affected suites.

- [ ] **Step 6: Update durable documentation**

Document schema/fields/trust boundaries, commands without real paths or secrets, exact SQLite/PostgreSQL results, commits, remaining operational blockers and the two future approvals: Stage B real read-only plan generation, then Stage C apply naming the executable digest/environment. Do not place real manifest, plan, receipt, workbook path or approved row data in Git.

- [ ] **Step 7: Run final finite checks and commit the handoff**

```bash
git diff --check
./scripts/codex-check
git add apps/assets/tests/test_controlled_asset_import_postgresql.py docs/data-dictionary/2026-12-03-current-model-baseline.md STATUS.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md docs/handoffs/2026-12-14-controlled-asset-import-implementation-handoff.md
git commit -m "docs: hand off controlled asset import"
```

Expected: both checks PASS before commit.

## Completion Gate

1. Every task has focused RED/GREEN evidence and its own commit.
2. Full SQLite and disposable PostgreSQL 16 suites pass at final branch head, including concurrency and named constraints.
3. System check, migration drift, full branch-range `git diff --check`, and `./scripts/codex-check` pass.
4. Fresh whole-branch review has no open Critical or Important finding.
5. No real reviewed workbook, real execution manifest, protected plan/receipt artifact or persistent business database was used.
6. The handoff explicitly requests separate authorization before Stage B real plan generation and again before Stage C apply; implementation completion authorizes neither.
