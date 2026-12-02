# Work-Order Classification and Exclusion Metadata Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add concurrency-safe report facts, final failure/rectification classification, structured exclusions, duplicate-primary linkage, and transition guards to repair and rectification work orders.

**Architecture:** Add a one-to-one `WorkOrderClassification` beside the generic `WorkOrder` and repair-only `RepairDetails`. A dedicated classification service owns edits with its own version, while the existing transition service validates the exact classification version for submission, withdrawal, and closure; the repair-details service shares the same lock order so stopped-production details cannot conflict with an inspection-rectification classification.

**Tech Stack:** Python 3.12, Django 5.2 LTS, PostgreSQL 16 production baseline, SQLite test settings, uv.

**Spec:** `docs/superpowers/specs/2026-12-02-work-order-classification-design.md`

**Status:** Complete on 2026-12-02. SQLite and PostgreSQL 16.15 full suites each passed 160 tests; role authorization and the other explicit non-goals remain open.

## Global Constraints

- Keep the slice inside `apps.workorders`; it may depend only on `apps.assets.Asset`, `settings.AUTH_USER_MODEL`, and Django.
- Preserve the existing five work-order states, six allowed transition edges, state events, separate execution/acceptance timestamps, and required `expected_state_version` behavior.
- Create classification rows only for repair and rectification work orders; maintenance orders retain current behavior.
- Preserve `RepairDetails` as the owner of discovery, occurrence, downtime, repair action, cause, and restoration data.
- Lock all participating `WorkOrder` rows in UUID order, then the current `RepairDetails` when applicable, then participating `WorkOrderClassification` rows in UUID order.
- Valid failure is allowed only on repair work orders. Inspection rectification is allowed on repair or rectification work orders, but never with stopped-production repair details.
- Excluded records terminate through withdrawal; valid failure and inspection rectification terminate through acceptance/closure.
- Do not implement permissions, real identity mapping, notifications, pages/APIs, inspection-source foreign keys, MES, dashboards, official-calendar behavior, attachments, or cause-analysis follow-up.
- Product behavior follows strict TDD: every production behavior first has a focused test observed failing for the expected missing capability.

## Review Focus

- A repair classified as inspection rectification must never become stopped-production through either classification-first or details-first update order — Tasks 2 and 3 test both paths.
- Duplicate links must reject self, cross-asset, missing, unclassified, excluded, and chained primaries; referenced primaries must stay report-complete and non-excluded — Task 2 tests every mutation.
- Whitespace-only symptoms/other notes, naive timestamps, and mismatched actor/time fields must fail without partial writes — Tasks 1 and 2 test database and service boundaries.
- Stale state, repair-details, or classification versions must never update facts or transition a version the caller did not inspect — Tasks 2 and 3 test each token independently.
- Migration of existing repair/rectification orders, including historical terminal orders, must create blank metadata without guessing values; maintenance orders remain without classification — Task 1 tests the migration path.

---

### Task 0: Record the Approved Slice

**Files:**
- Modify: `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`
- Create: `docs/superpowers/specs/2026-12-02-work-order-classification-design.md`
- Create: `docs/superpowers/plans/2026-12-02-work-order-classification.md`

**Interfaces:**
- Consumes: approved Task 18C scope and the existing 18A/18B handoff.
- Produces: the durable design and executable plan for the bounded slice.

- [x] **Step 1: Verify documentation integrity**

Run: `git diff --check && ./scripts/codex-check`

Expected: no whitespace errors and `codex-check: PASS`.

- [x] **Step 2: Commit the approved design and plan**

```bash
git add docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md docs/superpowers/specs/2026-12-02-work-order-classification-design.md docs/superpowers/plans/2026-12-02-work-order-classification.md
git commit -m "docs: plan work order classification"
```

### Task 1: Classification Model, Migration, and Creation Lifecycle

**Files:**
- Modify: `apps/workorders/models.py`
- Create: `apps/workorders/migrations/0004_workorderclassification.py`
- Modify: `apps/workorders/services/transitions.py`
- Modify: `apps/workorders/tests/test_models.py`
- Modify: `apps/workorders/tests/test_migrations.py`
- Modify: `apps/workorders/tests/test_transitions.py`

**Interfaces:**
- Consumes: `WorkOrder`, `create_work_order(...)`, `settings.AUTH_USER_MODEL`, and migration `workorders.0003_repairdetails`.
- Produces: `WorkOrderClassification` with one-to-one primary-key `work_order`, `classification_version`, report fields, classification/exclusion fields, duplicate-primary relation, classifier fields, timestamps, and boolean classification properties.
- Produces: `ReportSource` values `""`, `manual_report`, `inspection_finding`.
- Produces: `EventClassification` values `""`, `valid_failure`, `inspection_rectification`, `excluded`.
- Produces: `ExclusionReason` values `""`, `duplicate`, `no_fault_reproduced`, `data_entry_error`, `reporter_withdrew`, `request_canceled`, `other`.
- Changes: `create_work_order(...)` creates one blank classification row in its existing transaction only for repair and rectification orders.
- Migration: creates the table/constraints and backfills blank rows for all existing repair and rectification orders, including terminal records.

- [x] **Step 1: Write failing model-shape, property, and constraint tests**

In `test_models.py`, import `WorkOrderClassification` through the existing guarded-import pattern and add tests named:

- `test_classification_exposes_exact_choice_values_defaults_and_properties`
- `test_unclassified_record_rejects_exclusion_or_classifier_fields`
- `test_included_classification_requires_classifier_and_rejects_exclusion_fields`
- `test_excluded_classification_requires_reason_and_classifier`
- `test_duplicate_reason_requires_primary_and_other_reasons_reject_it`
- `test_other_reason_requires_note_and_other_reasons_reject_it`
- `test_duplicate_primary_cannot_reference_self`
- `test_classification_protects_reporter_classifier_and_primary`

Assert these exact named constraints:

- `workorders_classification_report_source_valid`
- `workorders_classification_event_type_valid`
- `workorders_classification_exclusion_reason_valid`
- `workorders_classification_fields_match_event_type`
- `workorders_classification_duplicate_matches_reason`
- `workorders_classification_note_matches_reason`
- `workorders_classification_not_self_duplicate`

Use literal fixtures and `transaction.atomic()` around every expected `IntegrityError`. The properties must report true only for their matching exact event value.

- [x] **Step 2: Write failing migration and creation-lifecycle tests**

Extend `test_migrations.py` with a migration test from `workorders.0003_repairdetails` to `workorders.0004_workorderclassification`. Create maintenance, repair, and rectification orders in the historical app state, including one terminal reactive order, then assert repair/rectification receive blank rows and maintenance does not. Restore leaf migrations in cleanup.

In `WorkOrderCreationTests`, add tests that assert:

- repair and rectification creation each write exactly one blank classification row;
- maintenance creation writes no classification row;
- forced state-event failure rolls back the order, reactive details/classification rows, and event together.

- [x] **Step 3: Run Task 1 tests and verify RED**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.workorders.tests.test_models apps.workorders.tests.test_migrations apps.workorders.tests.test_transitions.WorkOrderCreationTests --verbosity 2`

Expected: FAIL because `WorkOrderClassification`, migration `0004`, and reactive-order creation are missing.

- [x] **Step 4: Implement `WorkOrderClassification` and named constraints**

Add the exact enums and fields from the spec. Use `CASCADE` for the one-to-one work-order link, `PROTECT` for `reported_by`, `classified_by`, and `duplicate_primary`, `related_name="classification"` for the one-to-one link, and `related_name="duplicate_reports"` for the primary relation. `classification_version` is `PositiveBigIntegerField(default=0)`.

Implement `is_valid_failure`, `is_inspection_rectification`, and `is_excluded` as read-only properties comparing exact enum values. Database checks enforce enum membership and static same-row combinations; service checks will own whitespace and cross-row/cross-table rules.

- [x] **Step 5: Implement migration `0004_workorderclassification`**

Create the model and named constraints, then use `RunPython` to bulk-create missing blank classification rows for historical `order_type__in=("repair", "rectification")` records. The reverse data operation is a no-op because reversing the schema removes the table. Do not infer report/classification values for historical records.

- [x] **Step 6: Extend reactive-order creation inside the existing transaction**

In `create_work_order`, create a blank `WorkOrderClassification` after the work order (and after blank `RepairDetails` for repair) but before the creation event. Do not create it for maintenance and do not catch transactional failures.

- [x] **Step 7: Run Task 1 tests and verify GREEN**

Run the Task 1 command from Step 3.

Expected: PASS; exact choices/defaults, database combinations, migration backfill, type-specific creation, `PROTECT`, and rollback all pass.

- [x] **Step 8: Verify migration drift**

Run: `DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings`

Expected: `No changes detected`.

- [x] **Step 9: Commit Task 1**

```bash
git add apps/workorders/models.py apps/workorders/migrations/0004_workorderclassification.py apps/workorders/services/transitions.py apps/workorders/tests/test_models.py apps/workorders/tests/test_migrations.py apps/workorders/tests/test_transitions.py
git commit -m "feat: add work order classification metadata"
```

### Task 2: Concurrency-Safe Classification Service and Repair Consistency

**Files:**
- Create: `apps/workorders/services/classifications.py`
- Create: `apps/workorders/tests/test_classifications.py`
- Modify: `apps/workorders/services/repairs.py`
- Modify: `apps/workorders/tests/test_repairs.py`

**Interfaces:**
- Consumes: Task 1 model/enums, `WorkOrder.state_version`, `RepairDetails`, and existing repair update service.
- Produces: `InvalidWorkOrderClassification(ValueError)`.
- Produces: `update_work_order_classification(*, work_order_id: UUID, expected_state_version: int, expected_classification_version: int, report_source: str, reported_by: AbstractBaseUser | None, reported_at: datetime | None, observed_symptoms: str, event_classification: str, exclusion_reason: str = "", exclusion_note: str = "", duplicate_primary_id: UUID | None = None, actor: AbstractBaseUser | None, classified_at: datetime | None = None) -> WorkOrderClassification`.
- Changes: `update_repair_details(...)` locks the classification after repair details and rejects `production_impact=stopped` while the current event classification is `inspection_rectification`.
- Preserves: `WorkOrder.DoesNotExist` and a missing current `WorkOrderClassification.DoesNotExist`; invalid/missing duplicate primaries raise `InvalidWorkOrderClassification` without partial writes.

- [x] **Step 1: Write failing successful-update and normalization tests**

In `test_classifications.py`, create pending/in-progress reactive orders through the public creation service and add:

- `test_update_records_manual_valid_failure_and_increments_only_classification_version`
- `test_update_records_inspection_rectification_for_repair_and_rectification`
- `test_update_records_each_structured_exclusion_reason`
- `test_update_trims_symptoms_and_other_note`
- `test_update_can_store_incomplete_unclassified_report_facts`
- `test_update_uses_actor_and_explicit_or_current_classified_time`

Assert every persisted field, state/details/classification versions, and the returned database row. Use hand-written expected values, not model helpers, for the persisted assertions.

- [x] **Step 2: Write failing field, state, and version rejection tests**

Add table-driven tests:

- `test_update_rejects_unknown_enums_without_writes`
- `test_update_rejects_whitespace_only_symptoms_or_other_note_without_writes`
- `test_update_rejects_naive_reported_or_classified_times_without_writes`
- `test_update_rejects_classifier_field_mismatches_without_writes`
- `test_update_rejects_maintenance_awaiting_terminal_and_missing_rows`
- `test_update_rejects_stale_state_and_classification_versions_separately`
- `test_update_rejects_valid_failure_on_rectification`
- `test_update_rejects_inspection_rectification_for_stopped_repair`
- `test_save_failure_rolls_back_all_fields_and_version`

Snapshot all classification fields plus all three versions where applicable, then refresh and compare the complete snapshot after each rejection.

- [x] **Step 3: Write failing duplicate-primary tests**

Add focused tests:

- `test_duplicate_requires_same_asset_complete_nonexcluded_primary`
- `test_duplicate_rejects_self_cross_asset_missing_unclassified_and_excluded_primary`
- `test_duplicate_rejects_another_duplicate_as_primary`
- `test_referenced_primary_cannot_clear_report_facts_or_classification`
- `test_referenced_primary_cannot_become_excluded_but_can_switch_included_type`
- `test_duplicate_primary_is_protected_from_deletion`

Use fixed UUIDs that sort in the opposite order from creation order so the implementation must not rely on current-first locking. Assert behavior, rollback, and stable linkage; do not assert on mocked query methods.

- [x] **Step 4: Write failing repair/classification consistency tests**

In `test_repairs.py`, add:

- `test_stopped_details_rejected_when_repair_is_classified_rectification`
- `test_not_stopped_details_remain_allowed_for_rectification`
- `test_stopped_details_remain_allowed_for_valid_failure_or_unclassified`
- `test_consistency_failure_rolls_back_details_and_version`

These tests cover classification-first update order; the classification tests cover details-first order.

- [x] **Step 5: Run Task 2 tests and verify RED**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.workorders.tests.test_classifications apps.workorders.tests.test_repairs --verbosity 2`

Expected: FAIL because the classification service and repair cross-check do not exist.

- [x] **Step 6: Implement normalization and validation helpers**

In `classifications.py`, add private helpers that:

- normalize symptoms/notes and reject nonempty raw whitespace;
- validate enum values and timezone-aware timestamps;
- enforce classifier/time and exclusion-field combinations;
- define one shared “complete report facts plus included classification” predicate for transition guards and duplicate-primary validation;
- validate order-type/repair-impact combinations.

Helpers raise `InvalidWorkOrderClassification` before database constraints and never call `full_clean()`.

- [x] **Step 7: Implement ordered locking and `update_work_order_classification`**

Inside one `transaction.atomic()` block:

1. Normalize UUID inputs and load all participating work orders with `select_for_update().filter(pk__in=...).order_by("pk")`.
2. Identify the current order, reject missing/invalid primary IDs, then lock current `RepairDetails` when the current order is repair.
3. Lock participating classifications with `select_for_update().filter(work_order_id__in=...).order_by("work_order_id")`.
4. Validate type, editable state, both versions, fields, type/impact combination, primary completeness, and incoming duplicate references to the current order.
5. Assign once, increment only `classification_version`, and save normalized fields plus `updated_at`.

Do not silently create missing current rows or accept a primary classification through a chained duplicate.

- [x] **Step 8: Extend `update_repair_details` with the reciprocal guard**

After locking `WorkOrder` and `RepairDetails`, lock the existing classification row. If the proposed impact is `stopped` and the current event type is `inspection_rectification`, raise `InvalidRepairDetails` before assignment. Keep maintenance/non-repair behavior and the existing two-version checks unchanged.

- [x] **Step 9: Run Task 2 tests and verify GREEN**

Run the Task 2 command from Step 5.

Expected: PASS; successful variants, normalization, exclusions, duplicate relationships, lock-compatible mutation rules, cross-service consistency, concurrency conflicts, and rollback pass.

- [x] **Step 10: Commit Task 2**

```bash
git add apps/workorders/services/classifications.py apps/workorders/services/repairs.py apps/workorders/tests/test_classifications.py apps/workorders/tests/test_repairs.py
git commit -m "feat: classify reactive work orders"
```

### Task 3: Submission, Withdrawal, and Closure Classification Guards

**Files:**
- Modify: `apps/workorders/services/classifications.py`
- Modify: `apps/workorders/services/transitions.py`
- Modify: `apps/workorders/tests/test_transitions.py`

**Interfaces:**
- Consumes: Task 2 classification service outputs and existing repair submission/closure guards.
- Changes: `transition_work_order(..., expected_classification_version: int | None = None) -> WorkOrder`.
- Produces: private classification guards for submission/closure completeness and withdrawal/exclusion completeness.
- Preserves: maintenance transitions require no classification row/version; start and return transitions on reactive orders require no complete classification.

- [x] **Step 1: Update reactive test fixtures and write failing submission tests**

Extend the existing transition test helpers so successful repair/rectification submissions create and populate a classification through the public Task 2 service. Add:

- `test_complete_valid_failure_repair_can_submit_with_classification_version`
- `test_complete_not_stopped_repair_can_submit_as_inspection_rectification`
- `test_complete_rectification_can_submit_as_inspection_rectification`
- `test_not_stopped_repair_can_submit_as_valid_failure`
- `test_submission_rejects_missing_report_fact_unclassified_or_excluded`
- `test_submission_rejects_missing_or_stale_classification_version_without_writes`
- `test_stopped_repair_cannot_submit_as_inspection_rectification`

Each rejection asserts status, all versions/timestamps, classification content, and event count are unchanged.

- [x] **Step 2: Write failing withdrawal tests**

Add:

- `test_complete_exclusion_can_withdraw_from_pending_or_in_progress`
- `test_withdrawal_rejects_included_or_incomplete_classification`
- `test_withdrawal_requires_both_structured_exclusion_and_state_event_reason`
- `test_duplicate_withdrawal_preserves_primary_link_and_excludes_duplicate_event`
- `test_maintenance_withdrawal_does_not_require_classification_version`

Assert the structured exclusion remains frozen after withdrawal and the free-text state-event reason remains trimmed and separate.

- [x] **Step 3: Write failing closure, return, and rollback tests**

Add:

- `test_valid_failure_and_rectification_close_with_exact_classification_version`
- `test_close_rejects_missing_stale_incomplete_or_excluded_classification`
- `test_return_edit_resubmit_requires_new_classification_version`
- `test_classification_cannot_change_while_awaiting_acceptance_or_terminal`
- `test_start_and_return_do_not_require_classification_version`
- `test_event_failure_rolls_back_state_when_classification_guard_passed`

Existing repair tests must continue to prove the details version and restoration guard independently of classification version.

- [x] **Step 4: Run transition tests and verify RED**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.workorders.tests.test_transitions --verbosity 2`

Expected: FAIL because the transition service does not accept or validate a classification version and lacks classification/exclusion guards.

- [x] **Step 5: Implement reusable classification transition guards**

In `classifications.py`, add private helpers for:

- submission/closure: complete report facts plus `valid_failure` or `inspection_rectification`, including order-type and production-impact compatibility;
- withdrawal: complete report facts plus `excluded`, including duplicate/note combinations.

They consume a locked `WorkOrderClassification` and optional locked `RepairDetails`, and raise `InvalidWorkOrderClassification`.

- [x] **Step 6: Integrate classification locking and guards into `transition_work_order`**

After the existing work-order legality checks, use the fixed lock order `WorkOrder` → `RepairDetails` when applicable → `WorkOrderClassification`. Require and compare `expected_classification_version` for reactive submission, withdrawal, and closure, then run the matching helper. Translate classification errors to `InvalidWorkOrderTransition` and preserve the existing transaction/event write path.

Do not require classification for maintenance, pending→in-progress, or awaiting-acceptance→in-progress. Do not alter allowed state edges.

- [x] **Step 7: Run all work-order tests and verify GREEN**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.workorders.tests --verbosity 2`

Expected: PASS; all prior state/repair behavior and new classification submission/withdrawal/closure behavior pass.

- [x] **Step 8: Commit Task 3**

```bash
git add apps/workorders/services/classifications.py apps/workorders/services/transitions.py apps/workorders/tests/test_transitions.py
git commit -m "feat: guard classified work order transitions"
```

### Task 4: Documentation Reconciliation and Full Verification

**Files:**
- Modify: `CONTEXT.md`
- Modify: `STATUS.md`
- Modify: `docs/superpowers/specs/2026-12-02-work-order-classification-design.md`
- Modify: `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`
- Modify: `docs/superpowers/plans/2026-12-02-work-order-classification.md`

**Interfaces:**
- Consumes all public interfaces from Tasks 1–3.
- Records only Task 18C classification/exclusion metadata as complete.
- Keeps role authorization, notifications, pages/APIs, inspection-source foreign keys, cause-analysis follow-up, MES, official-calendar work, and production identity/deployment parameters open.

- [x] **Step 1: Reconcile durable project documentation**

Mark the design approved and this implementation plan complete. Update `CONTEXT.md` with the delivered model/service/guard semantics. Update `STATUS.md` with exact migrations, verification counts, blockers, and the next bounded task. In the backlog, check Task 18C only; preserve separate role authorization and all wider Task 18 items.

- [x] **Step 2: Run the complete SQLite suite**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 2`

Expected: PASS with zero failures; record the exact fresh test count.

- [x] **Step 3: Run Django and repository checks**

Run: `DEBUG=true uv run python manage.py check`

Expected: `System check identified no issues (0 silenced).`

Run: `DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings`

Expected: `No changes detected`.

Run: `git diff --check`

Expected: exit 0 with no output.

Run: `./scripts/codex-check`

Expected: `codex-check: PASS`.

- [x] **Step 4: Run the complete suite on disposable PostgreSQL 16**

Initialize a disposable PostgreSQL 16 cluster outside the repository, apply migrations through `workorders.0004_workorderclassification`, and run:

`env DEBUG=true ALLOWED_HOSTS=testserver,example.test,localhost DB_NAME=tpm_test DB_USER=tpm_test DB_PASSWORD= DB_HOST=127.0.0.1 DB_PORT=<temporary-port> uv run python manage.py test --settings=config.settings --verbosity 2`

Expected: PASS with the same test count as SQLite. Stop and remove the disposable cluster after recording evidence.

- [x] **Step 5: Commit Task 4**

```bash
git add CONTEXT.md STATUS.md docs/superpowers/specs/2026-12-02-work-order-classification-design.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md docs/superpowers/plans/2026-12-02-work-order-classification.md
git commit -m "docs: record work order classification delivery"
```
