# Asset Full-Fidelity Model Expansion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expand `Asset` and add append-only approval evidence so every reviewed asset value can be stored without importing any reviewed workbook rows.

**Architecture:** Keep operational values used by routine equipment queries directly on `Asset`, including a protected self-parent relation. Store workbook hashes, source rows, review note, and exact tagged literals in one `AssetApprovalSnapshot` per asset. One schema migration adds the complete shape without backfill or business-row creation.

**Tech Stack:** Python 3.12, Django 5.2 LTS, PostgreSQL 16, SQLite test settings, uv

**Spec:** `docs/superpowers/specs/2026-12-13-asset-full-fidelity-model-design.md`

## Global Constraints

- Do not import the approved 70 assets or add an import command.
- Do not change the existing asset form, pages, classic nine-column importer, QR routes, permissions, work orders, or metrics.
- Leave every new field empty/`NULL` for existing assets; do not infer `commissioning_value` from `commissioning_year`.
- Allow blank, duplicate, and case-variant serial numbers; never add a serial uniqueness constraint.
- Keep `model_mark` independent from `model` and `commissioning_year` required and unchanged.
- Treat snapshot evidence as application-level append-only across instance and queryset ORM paths; do not claim protection against privileged SQL.
- Keep current runtime versions and production dependencies unchanged.
- Do not modify `/Users/louiswang/Maintenance/TPM`; it contains user-owned changes.

## Review Focus

- Existing assets and work orders must migrate without inferred values or snapshots; `test_forward_migration_preserves_existing_asset_without_backfill` pins this in Task 1.
- Blank, duplicate, and case-variant serials must remain valid; `test_serial_number_is_optional_and_not_unique` pins this in Task 1.
- Multi-level parent cycles must fail without recursion or partial writes; `test_asset_full_clean_rejects_indirect_parent_cycle` pins this in Task 2.
- Booleans, non-finite numbers, and unknown approved types must not be misclassified or silently stringified; `test_serialize_approved_values_rejects_ambiguous_and_unknown_types` pins this in Task 3.
- Queryset, bulk, and conflict-update paths must not mutate snapshots; `test_snapshot_queryset_and_bulk_mutation_paths_are_rejected` pins this in Task 4.

---

## File Structure

- Modify `apps/assets/models.py`: fields, constraints, parent validation, snapshot, immutable manager/queryset.
- Create `apps/assets/migrations/0003_asset_full_fidelity.py`: the only schema migration.
- Create `apps/assets/services/asset_approval_evidence.py`: commissioning normalization and Version 1 tagged evidence.
- Modify `apps/assets/tests/test_models.py`: operational fields, constraints, and parent behavior.
- Create `apps/assets/tests/test_asset_approval_evidence.py`: normalization and tagged-evidence contracts.
- Create `apps/assets/tests/test_asset_approval_snapshot.py`: snapshot validation and immutability.
- Create `apps/assets/tests/test_migrations.py`: no-backfill forward migration proof.
- Modify the data dictionary, `STATUS.md`, backlog, and create the delivery handoff in Task 5.

### Task 1: Add the complete schema in one migration without backfill

**Files:**
- Modify: `apps/assets/models.py`
- Create: `apps/assets/migrations/0003_asset_full_fidelity.py`
- Modify: `apps/assets/tests/test_models.py`
- Create: `apps/assets/tests/test_migrations.py`

**Interfaces:**
- Produces `Asset.Criticality` with `""`, `"A"`, `"B"`, `"C"`.
- Adds `Asset.parent`, `serial_number`, `criticality`, `commissioning_value`, `description`, and `model_mark` with spec-defined types/defaults.
- Produces `AssetApprovalSnapshot` with `asset`, `schema_version`, workbook hashes, review/source rows, duplicate flag, approved values, review note, and timestamp.
- Produces schema-only migration `assets.0003_asset_full_fidelity` with no `RunPython`.

- [ ] **Step 1: Write failing model-shape tests**

Add `test_asset_extended_fields_default_to_unrecorded_values`, `test_serial_number_is_optional_and_not_unique`, `test_model_mark_is_independent_from_model`, `test_criticality_choices_and_field_metadata`, and `test_asset_approval_snapshot_has_one_to_one_protected_shape`. Pin exact defaults, choices, reverse names, primary key, and `PROTECT` metadata.

- [ ] **Step 2: Run model tests to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_models --settings=config.test_settings --verbosity 2`

Expected: FAIL because the fields, enum, and snapshot do not exist.

- [ ] **Step 3: Add schema declarations and named checks**

Add spec-defined fields. Add checks allowing only empty/A/B/C criticality, rejecting `parent_id == id`, requiring snapshot schema version `1`, and requiring positive review row numbers. Add no validation/immutability methods yet.

- [ ] **Step 4: Generate and inspect the only migration**

Run: `env DEBUG=true uv run python manage.py makemigrations assets --name asset_full_fidelity --settings=config.test_settings`

Expected: only `0003_asset_full_fidelity.py`; it contains all additions and four checks, no `RunPython`, no existing-field alteration, and no retained `db_default`.

- [ ] **Step 5: Run model tests to verify GREEN**

Run the Step 2 command. Expected: PASS.

- [ ] **Step 6: Write the failing forward-migration test**

Use `MigrationExecutor` with `migrate_from = [("assets", "0002_asset_import_batch"), ("workorders", "0004_workorderclassification")]` and `migrate_to = [("assets", "0003_asset_full_fidelity"), ("workorders", "0004_workorderclassification")]`. Create a historical asset and referencing work order before migration. In `test_forward_migration_preserves_existing_asset_without_backfill`, assert the UUID/current fields/work-order relation are unchanged, parent is `NULL`, new text fields are empty, snapshot count is zero, and cleanup restores all leaf migrations.

- [ ] **Step 7: Run migration test and add database-check tests**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_migrations --settings=config.test_settings --verbosity 2`

Expected: PASS. Then add `IntegrityError` tests for invalid criticality, direct self-parenting, schema version other than 1, and review row 0; assert valid empty/A/B/C and a normal parent persist.

- [ ] **Step 8: Run Task 1 suite and commit**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_models apps.assets.tests.test_migrations --settings=config.test_settings --verbosity 1`

Expected: PASS.

```bash
git add apps/assets/models.py apps/assets/migrations/0003_asset_full_fidelity.py apps/assets/tests/test_models.py apps/assets/tests/test_migrations.py
git commit -m "feat: add full-fidelity asset schema"
```

### Task 2: Normalize commissioning values and validate parent graphs

**Files:**
- Create: `apps/assets/services/asset_approval_evidence.py`
- Modify: `apps/assets/models.py`
- Create: `apps/assets/tests/test_asset_approval_evidence.py`
- Modify: `apps/assets/tests/test_models.py`

**Interfaces:**
- Produces `normalize_commissioning_value(value: object) -> str`.
- Accepts blank/`None`, trimmed strings, non-boolean integers, finite `Decimal`/float, `date`, and `datetime`; otherwise raises `ValidationError`.
- Adds `Asset.clean()` for direct/indirect parent cycles; `save()` still does not call `full_clean()` automatically.

- [ ] **Step 1: Write failing normalization tests**

Assert `None`/whitespace → empty; trimmed string; `2020`/`2020.0` → `"2020"`; `Decimal("2020.500")` → `"2020.5"`; no exponent notation; ISO date; datetime with microseconds/offset; and rejection of booleans, NaN, infinities, and unknown objects.

- [ ] **Step 2: Run normalization tests to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_asset_approval_evidence.CommissioningValueTests --settings=config.test_settings --verbosity 2`

Expected: FAIL because the service does not exist.

- [ ] **Step 3: Implement `normalize_commissioning_value` and verify GREEN**

Check `bool` before `int`, `datetime` before `date`, floats through `Decimal(str(value))`, reject non-finite values, render with `format(value, "f")`, then remove insignificant fractional zeros.

Run the Step 2 command. Expected: PASS.

- [ ] **Step 4: Write failing parent tests**

Add `test_asset_full_clean_accepts_blank_parent_and_acyclic_chain`, direct-cycle rejection, `test_asset_full_clean_rejects_indirect_parent_cycle`, and a legacy-cycle termination test installed via queryset updates.

- [ ] **Step 5: Run parent tests to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_models.AssetModelTests --settings=config.test_settings --verbosity 2`

Expected: FAIL because ancestors are not inspected.

- [ ] **Step 6: Implement bounded parent validation**

Walk ancestor IDs with a `seen` set seeded by the current UUID. Raise `ValidationError({"parent": ...})` on repetition; terminate on `NULL` or missing row; call superclass validation.

- [ ] **Step 7: Run regressions and commit**

Run:

```bash
env DEBUG=true uv run python manage.py test apps.assets.tests.test_asset_approval_evidence apps.assets.tests.test_models --settings=config.test_settings --verbosity 1
env DEBUG=true uv run python manage.py test apps.assets.tests --settings=config.test_settings --verbosity 1
```

Expected: PASS.

```bash
git add apps/assets/models.py apps/assets/services/asset_approval_evidence.py apps/assets/tests/test_asset_approval_evidence.py apps/assets/tests/test_models.py
git commit -m "feat: validate extended asset values"
```

### Task 3: Define Version 1 evidence and snapshot validation

**Files:**
- Modify: `apps/assets/services/asset_approval_evidence.py`
- Modify: `apps/assets/models.py`
- Modify: `apps/assets/tests/test_asset_approval_evidence.py`
- Create: `apps/assets/tests/test_asset_approval_snapshot.py`

**Interfaces:**
- Produces `APPROVAL_SCHEMA_VERSION = 1` and hard-coded `APPROVAL_HEADERS_V1` with the exact 15 spec headers.
- Produces `serialize_approved_values(values: tuple[object, ...]) -> dict[str, object]` and `validate_approved_values(payload: object) -> None`.
- Adds `AssetApprovalSnapshot.clean()` and initial `save()` validation; mutation protection is Task 4.

- [ ] **Step 1: Write failing canonical serialization tests**

Pin all 15 headers and exact tags for blank, string, integer, decimal, float, boolean, date, and datetime. Assert decimal strings never use exponents, `Decimal` evidence retains fractional zeros, datetime precision/offset remains, and formula-like static strings remain strings.

- [ ] **Step 2: Run serialization tests to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_asset_approval_evidence.ApprovedValueSerializationTests --settings=config.test_settings --verbosity 2`

Expected: FAIL because constants and serializer do not exist.

- [ ] **Step 3: Implement serializer/validator and Review Focus failures**

Hard-code headers rather than aliasing workbook constants; add a regression equality assertion to require explicit versioning on future header changes. Add `test_serialize_approved_values_rejects_ambiguous_and_unknown_types` for boolean-vs-integer, non-finite values, unknown objects/tags, and length mismatch. Never stringify unknown types.

- [ ] **Step 4: Run evidence suite**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_asset_approval_evidence --settings=config.test_settings --verbosity 1`

Expected: PASS.

- [ ] **Step 5: Write failing snapshot-validation tests**

Cover valid initial save; invalid hash case/length/hex; empty/duplicate/descending/nonpositive/boolean/noninteger source rows; wrong schema/header/tag/length; normalized review-note mismatch; normalized Asset ID mismatch; duplicate one-to-one creation; and snapshot `PROTECT` on asset deletion.

- [ ] **Step 6: Run snapshot suite to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_asset_approval_snapshot --settings=config.test_settings --verbosity 2`

Expected: FAIL because semantic validation is absent.

- [ ] **Step 7: Implement snapshot validation**

Require lowercase 64-character hex hashes, strictly increasing positive non-boolean integer source rows, exact Version 1 payload, review-note equality after trimmed-text normalization, and approved Asset ID equality after `normalize_asset_code`. Initial instance `save()` calls `full_clean()`.

- [ ] **Step 8: Verify, check drift, and commit**

Run:

```bash
env DEBUG=true uv run python manage.py test apps.assets.tests.test_asset_approval_evidence apps.assets.tests.test_asset_approval_snapshot --settings=config.test_settings --verbosity 1
env DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings
```

Expected: PASS and `No changes detected`.

```bash
git add apps/assets/models.py apps/assets/services/asset_approval_evidence.py apps/assets/tests/test_asset_approval_evidence.py apps/assets/tests/test_asset_approval_snapshot.py
git commit -m "feat: validate asset approval evidence"
```

### Task 4: Enforce append-only evidence across ORM paths

**Files:**
- Modify: `apps/assets/models.py`
- Modify: `apps/assets/tests/test_asset_approval_snapshot.py`

**Interfaces:**
- Produces `AssetApprovalSnapshotQuerySet` and `AssetApprovalSnapshotManager` as default `objects`.
- Allows validated `create()`, nonmutating `get_or_create()`, and plain `bulk_create()`.
- Rejects instance update/delete, queryset update/delete, `bulk_update`, `update_or_create`, and bulk conflict-ignore/update with `ValidationError`.

- [ ] **Step 1: Write failing instance immutability tests**

After valid creation, assert changed second `save()` and instance `delete()` raise and leave the row exact.

- [ ] **Step 2: Run immutability tests to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_asset_approval_snapshot.AssetApprovalSnapshotImmutabilityTests --settings=config.test_settings --verbosity 2`

Expected: FAIL because mutation is still possible.

- [ ] **Step 3: Guard instance update and delete**

Permit `save()` only while `_state.adding`; reject every later save regardless of `update_fields`; always reject instance delete.

- [ ] **Step 4: Write failing queryset/bulk test**

Add `test_snapshot_queryset_and_bulk_mutation_paths_are_rejected` for queryset update/delete, manager bulk update, `update_or_create`, conflict-ignore/update bulk modes, safe existing `get_or_create`, and plain bulk creation for a different asset.

- [ ] **Step 5: Run queryset test to verify RED**

Run the Step 2 command. Expected: FAIL on default manager/queryset paths.

- [ ] **Step 6: Implement immutable queryset/manager**

Override only specified mutation paths and conflict modes. Delegate reads and safe creation. State in code documentation that plain bulk creation is reserved for a future fully validating import service.

- [ ] **Step 7: Run regressions, drift check, and commit**

Run:

```bash
env DEBUG=true uv run python manage.py test apps.assets.tests.test_asset_approval_snapshot --settings=config.test_settings --verbosity 1
env DEBUG=true uv run python manage.py test apps.assets.tests apps.workorders.tests --settings=config.test_settings --verbosity 1
env DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings
```

Expected: PASS and `No changes detected`.

```bash
git add apps/assets/models.py apps/assets/tests/test_asset_approval_snapshot.py
git commit -m "feat: protect asset approval snapshots"
```

### Task 5: Verify PostgreSQL and document the no-import handoff

**Files:**
- Modify: `docs/data-dictionary/2026-12-03-current-model-baseline.md`
- Modify: `STATUS.md`
- Modify: `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`
- Create: `docs/handoffs/2026-12-13-asset-full-fidelity-model-handoff.md`

**Interfaces:**
- Produces durable documentation of model fields, relation, choices, constraints, evidence schema, migration, verification, and continuing no-import gate.

- [ ] **Step 1: Run the complete SQLite suite**

Run: `env DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 1`

Expected: all tests PASS; record exact count/duration.

- [ ] **Step 2: Run finite checks**

```bash
env DEBUG=true uv run python manage.py check --settings=config.test_settings
env DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings
git diff --check
./scripts/codex-check
```

Expected: no system issues, `No changes detected`, clean diff check, and `codex-check: PASS`.

- [ ] **Step 3: Run the complete suite on disposable PostgreSQL 16**

Create a disposable cluster outside the repository on an unused loopback port, apply all migrations, and run:

`env DEBUG=true ALLOWED_HOSTS=testserver,example.test,localhost DB_NAME=tpm_test DB_USER=tpm_test DB_PASSWORD= DB_HOST=127.0.0.1 DB_PORT=<temporary-port> uv run python manage.py test --settings=config.settings --verbosity 1`

Expected: same count as SQLite passes, including named constraint tests. Stop the server, confirm the port is released, and remove only the recorded disposable cluster directory.

- [ ] **Step 4: Reconfirm the data boundary**

Without opening real workbooks, record that verification created no business `Asset` or `AssetApprovalSnapshot` outside test transactions. Do not run the preview command or any importer.

- [ ] **Step 5: Update dictionary, status, backlog, and handoff**

Document all fields/empty semantics, parent `PROTECT` and cycle boundary, choices/constraints, Version 1 snapshot and append-only limitation, migration no-backfill result, exact SQLite/PostgreSQL evidence, changed files/commits, and next controlled-import design. Keep Task 5 identity, Task 12 catalog, maintenance/calendar, Task 19 surfaces, production readiness, MES, and import pending.

- [ ] **Step 6: Run documentation checks and commit**

```bash
git diff --check
./scripts/codex-check
git add docs/data-dictionary/2026-12-03-current-model-baseline.md STATUS.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md docs/handoffs/2026-12-13-asset-full-fidelity-model-handoff.md
git commit -m "docs: hand off full-fidelity asset model"
```

Expected: both checks PASS before commit.

## Completion Gate

1. Run full SQLite and disposable PostgreSQL suites at final branch head.
2. Run system check, migration drift check, `git diff --check`, and `./scripts/codex-check`.
3. Perform a fresh whole-branch review with no open Critical or Important finding.
4. Preserve the pre-existing uncommitted merged-handoff file unless the user separately authorizes its disposition.
5. State explicitly that no reviewed workbook row was imported and controlled import still requires a separate approved design.
