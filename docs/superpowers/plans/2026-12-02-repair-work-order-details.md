# Repair Work-Order Details Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add structured repair details, concurrency-safe editing, and repair-specific submission/closure guards to the existing work-order core.

**Architecture:** Add a one-to-one `RepairDetails` model beside the generic `WorkOrder`. A dedicated repair-details service owns edits while the existing locked transition service validates the exact details version during submission and closure; model constraints protect field combinations and both services preserve atomic rollback.

**Tech Stack:** Python 3.12, Django 5.2 LTS, PostgreSQL 16 production baseline, SQLite test settings, uv.

**Spec:** `docs/superpowers/specs/2026-12-02-repair-work-order-details-design.md`

## Global Constraints

- Keep the slice inside `apps.workorders`; it may depend only on `apps.assets.Asset`, `settings.AUTH_USER_MODEL`, and Django.
- Preserve the existing five work-order states, six allowed transition edges, separate execution/acceptance timestamps, state events, and required `expected_state_version` behavior.
- `RepairDetails` is one-to-one with repair work orders; maintenance and rectification orders do not receive repair details.
- Repair details may be edited only while the work order is in progress and only through the repair-details service.
- Lock order is always `WorkOrder` first, then `RepairDetails`.
- Unknown occurrence, no production stop, pending cause analysis, and not-restored equipment are explicit values, never inferred from blanks.
- Do not implement permissions, real identity mapping, notifications, pages/APIs, MES, attachments, active-order uniqueness, dashboards, or the cause-analysis follow-up workflow.
- Product behavior follows strict TDD: each production behavior first has a focused test observed failing for the expected missing capability.

## Review Focus

- Whitespace-only repair actions, treatment results, or identified causes must be rejected after normalization without partial writes — Tasks 2 and 3 test each field.
- Known/unknown occurrence combinations and occurrence-after-discovery inputs must fail consistently in both the update service and database constraints — Tasks 1 and 2 test them.
- Production-stop combinations must reject one-sided timestamps, timestamps on non-stop records, and recovery before stop — Tasks 1 and 2 test every combination.
- Stale state or details versions must never overwrite details or submit/close a version the caller did not inspect — Tasks 2 and 3 test state-version and details-version conflicts separately.
- Upgrading a database with existing repair orders must backfill one blank details row per repair order without creating rows for maintenance/rectification orders — Task 1 tests the migration path.

---

### Task 1: Repair Details Model, Migration, and Creation Lifecycle

**Files:**
- Modify: `apps/workorders/models.py`
- Create: `apps/workorders/migrations/0003_repairdetails.py`
- Modify: `apps/workorders/services/transitions.py`
- Modify: `apps/workorders/tests/test_models.py`
- Create: `apps/workorders/tests/test_migrations.py`
- Modify: `apps/workorders/tests/test_transitions.py`

**Interfaces:**
- Consumes: existing `WorkOrder`, `create_work_order(...)`, and `WorkOrder.OrderType`.
- Produces: `RepairDetails` with a one-to-one primary-key `work_order`, `details_version`, discovery/occurrence fields, production-impact/downtime fields, repair text fields, cause fields, equipment status, timestamps, `downtime_duration`, and `needs_cause_follow_up`.
- Produces: `RepairDetails.OccurrenceStatus` values `""`, `known`, `unknown`.
- Produces: `RepairDetails.ProductionImpact` values `""`, `not_stopped`, `stopped`.
- Produces: `RepairDetails.CauseStatus` values `""`, `identified`, `pending_analysis`.
- Produces: `RepairDetails.EquipmentStatus` values `""`, `restored`, `not_restored`.
- Changes: `create_work_order(...)` creates one blank `RepairDetails` in the same transaction only when `order_type=repair`.
- Migration: creates the model/constraints and backfills one blank row for every existing repair work order.

- [x] **Step 1: Write failing model-shape and constraint tests**

Add focused tests that assert exact enum values, default `details_version=0`, blank initial fields, timestamp properties, and the named constraints below. Cover:

- `test_repair_details_exposes_exact_choice_values_and_defaults`
- `test_occurrence_status_requires_matching_timestamp`
- `test_occurrence_cannot_follow_discovery`
- `test_production_impact_requires_matching_downtime_fields`
- `test_recovery_cannot_precede_stop`
- `test_identified_cause_requires_text_and_other_statuses_reject_it`
- `test_downtime_duration_and_follow_up_properties`

Use `transaction.atomic()` around expected `IntegrityError` cases so every subcase leaves the test transaction usable. Assert these exact constraint names are present in `RepairDetails._meta.constraints`:

- `workorders_repair_occurrence_status_valid`
- `workorders_repair_occurrence_time_matches_status`
- `workorders_repair_occurrence_not_after_discovery`
- `workorders_repair_production_impact_valid`
- `workorders_repair_downtime_matches_impact`
- `workorders_repair_recovery_not_before_stop`
- `workorders_repair_cause_status_valid`
- `workorders_repair_cause_matches_status`
- `workorders_repair_equipment_status_valid`

- [x] **Step 2: Write failing migration and creation-lifecycle tests**

In `test_migrations.py`, use `MigrationExecutor` to migrate from `workorders.0002_workorder_state_version` to `workorders.0003_repairdetails`. Create one work order of each type in the historical app state before migrating, then assert only the repair order receives a details row and restore the latest migration in cleanup.

In `WorkOrderCreationTests`, add tests that assert:

- repair creation writes the order, creation event, and blank details atomically;
- maintenance and rectification creation do not write details;
- a forced state-event write failure rolls back the repair order and details together.

- [x] **Step 3: Run Task 1 tests and verify RED**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.workorders.tests.test_models apps.workorders.tests.test_migrations apps.workorders.tests.test_transitions.WorkOrderCreationTests --verbosity 2`

Expected: FAIL because `RepairDetails`, migration `0003`, and repair-detail creation do not exist.

- [x] **Step 4: Implement `RepairDetails` and migration `0003_repairdetails`**

Add the exact fields/enums/constraints from the design. `repair_actions`, `treatment_result`, and `failure_cause` are text fields defaulting to blank. `details_version` is a `PositiveBigIntegerField(default=0)`. Use `on_delete=CASCADE` for the one-to-one relation and make it the primary key.

The migration must use `RunPython` after `CreateModel`/constraints to bulk-create missing blank details for historical `order_type="repair"` rows; its reverse is a no-op because reversing the model creation removes the table.

- [x] **Step 5: Extend repair creation in the existing transaction**

In `create_work_order`, create blank details immediately after the repair order and before the creation event. Do not create details for other types and do not add a compensating write or catch `IntegrityError`.

- [x] **Step 6: Run Task 1 tests and verify GREEN**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.workorders.tests.test_models apps.workorders.tests.test_migrations apps.workorders.tests.test_transitions.WorkOrderCreationTests --verbosity 2`

Expected: PASS; model combinations, migration backfill, type-specific creation, and rollback all pass.

- [x] **Step 7: Verify migration drift**

Run: `DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings`

Expected: `No changes detected`.

- [x] **Step 8: Commit Task 1**

```bash
git add apps/workorders/models.py apps/workorders/migrations/0003_repairdetails.py apps/workorders/services/transitions.py apps/workorders/tests/test_models.py apps/workorders/tests/test_migrations.py apps/workorders/tests/test_transitions.py
git commit -m "feat: add repair work order details"
```

### Task 2: Concurrency-Safe Repair Details Update Service

**Files:**
- Create: `apps/workorders/services/repairs.py`
- Create: `apps/workorders/tests/test_repairs.py`

**Interfaces:**
- Consumes: `WorkOrder`, `RepairDetails`, their enums, and both version fields from Task 1.
- Produces: `InvalidRepairDetails(ValueError)`.
- Produces: `update_repair_details(*, work_order_id: UUID, expected_state_version: int, expected_details_version: int, discovered_at: datetime | None, occurrence_status: str, occurred_at: datetime | None, production_impact: str, stopped_at: datetime | None, recovered_at: datetime | None, repair_actions: str, treatment_result: str, cause_status: str, failure_cause: str, equipment_status: str) -> RepairDetails`.
- Preserves: `WorkOrder.DoesNotExist` for a missing UUID and `RepairDetails.DoesNotExist` for a missing one-to-one row.

- [x] **Step 1: Write failing successful-update tests**

Add tests named:

- `test_update_accepts_known_occurrence_stopped_production_and_identified_cause`
- `test_update_accepts_unknown_occurrence_no_stop_and_pending_cause`
- `test_update_trims_text_and_increments_only_details_version`
- `test_update_returns_downtime_duration_for_stopped_production`

Assert every persisted field, both versions, and that the returned instance matches the database row.

- [x] **Step 2: Write failing rejection and rollback tests**

Add table-driven tests named:

- `test_update_rejects_unknown_enum_values_without_writes`
- `test_update_rejects_invalid_occurrence_combinations_without_writes`
- `test_update_rejects_invalid_downtime_combinations_without_writes`
- `test_update_rejects_invalid_cause_combinations_without_writes`
- `test_update_rejects_non_repair_and_non_in_progress_orders`
- `test_update_rejects_stale_state_and_details_versions_separately`
- `test_update_preserves_missing_order_and_missing_details_exceptions`
- `test_save_failure_rolls_back_every_detail_field_and_version`

For each rejection, snapshot all persisted fields and both versions, assert the exact exception class, refresh, and compare the complete snapshot.

- [x] **Step 3: Run repair service tests and verify RED**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.workorders.tests.test_repairs --verbosity 2`

Expected: FAIL because `apps.workorders.services.repairs` and its public interfaces do not exist.

- [x] **Step 4: Implement `InvalidRepairDetails` and `update_repair_details`**

Open one `transaction.atomic()` block, lock `WorkOrder` first and its `RepairDetails` second, then validate type, state, state version, details version, enums, timestamps, and cause combinations before assigning fields. Normalize text before validation. Save all supplied fields plus `details_version` and `updated_at` once; increment only `details_version`.

Use service validation to raise `InvalidRepairDetails` before a database constraint would raise `IntegrityError`. Do not call `full_clean()` or silently create missing details.

- [x] **Step 5: Run repair service tests and verify GREEN**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.workorders.tests.test_repairs --verbosity 2`

Expected: PASS; valid variants, trimming, concurrency conflicts, invalid combinations, and rollback pass.

- [x] **Step 6: Commit Task 2**

```bash
git add apps/workorders/services/repairs.py apps/workorders/tests/test_repairs.py
git commit -m "feat: add repair details update service"
```

### Task 3: Repair Submission and Closure Guards

**Files:**
- Modify: `apps/workorders/services/repairs.py`
- Modify: `apps/workorders/services/transitions.py`
- Modify: `apps/workorders/tests/test_transitions.py`

**Interfaces:**
- Consumes: Task 2 update service outputs and existing `transition_work_order` state/event transaction.
- Changes: `transition_work_order(..., expected_repair_details_version: int | None = None) -> WorkOrder`.
- Produces internal repair guards that run only for repair submission to `awaiting_acceptance` and repair closure to `closed`.
- Preserves all non-repair and other repair-transition behavior.

- [x] **Step 1: Write failing complete-submission tests**

Add a repair transition test base that creates a repair order, starts it with the current state version, and populates details through `update_repair_details`. Add:

- `test_complete_identified_cause_repair_can_submit`
- `test_complete_pending_cause_repair_can_submit`
- `test_not_restored_repair_can_submit_for_foreman_review`

Assert the order reaches awaiting acceptance, state version increments, details remain unchanged, and exactly one submission event is appended.

- [x] **Step 2: Write failing submission-rejection matrix**

Add `test_repair_submission_rejects_each_missing_or_invalid_required_value` with one subtest for each of: missing discovery, unrecorded occurrence status, unrecorded production impact, blank/whitespace repair actions, blank/whitespace treatment result, unrecorded cause status, identified cause with blank/whitespace text, unrecorded equipment status, missing details version, and stale details version.

Each subtest must assert status, state version, timestamps, details version/content, and event count are unchanged.

- [x] **Step 3: Write failing closure and resubmission tests**

Add:

- `test_restored_identified_cause_repair_can_close`
- `test_restored_pending_cause_repair_can_close_and_needs_follow_up`
- `test_not_restored_repair_cannot_close_without_writes`
- `test_close_rejects_missing_or_stale_details_version_without_writes`
- `test_return_edit_resubmit_requires_the_new_details_version`
- `test_repair_details_cannot_change_while_awaiting_acceptance`
- `test_non_repair_transitions_do_not_require_repair_details_version`
- `test_event_failure_rolls_back_repair_submission_state_and_event`

- [x] **Step 4: Run repair transition tests and verify RED**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.workorders.tests.test_transitions --verbosity 2`

Expected: FAIL because the transition service does not accept or validate a repair-details version and has no completeness/restoration guards.

- [x] **Step 5: Implement reusable repair validation guards**

In `repairs.py`, add private helpers that validate a locked details row for submission completeness and closure restoration using the same normalization/combination rules as the update service. They raise `InvalidRepairDetails`; the transition service translates that condition into `InvalidWorkOrderTransition` without exposing storage details.

- [x] **Step 6: Integrate repair guards into `transition_work_order`**

After locking/validating the work order and legal edge, lock `RepairDetails` only for repair submission/closure. Require `expected_repair_details_version`, compare it before completeness checks, require `equipment_status=restored` only for closure, then continue the existing state update/event write transaction unchanged.

Do not require repair details or their version for start, return, withdrawal, or any non-repair transition.

- [x] **Step 7: Run all work-order tests and verify GREEN**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.workorders.tests --verbosity 2`

Expected: PASS; all prior core tests and new repair model/service/transition tests pass.

- [x] **Step 8: Commit Task 3**

```bash
git add apps/workorders/services/repairs.py apps/workorders/services/transitions.py apps/workorders/tests/test_transitions.py
git commit -m "feat: guard repair submission and closure"
```

### Task 4: Documentation Reconciliation and Full Verification

**Files:**
- Modify: `CONTEXT.md`
- Modify: `STATUS.md`
- Modify: `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`
- Modify: `docs/superpowers/plans/2026-12-02-repair-work-order-details.md`

**Interfaces:**
- Consumes all public interfaces from Tasks 1–3.
- Records only the repair-details/submission/closure slice as complete.
- Keeps authorization, notifications, pages/APIs, exclusion/duplicate classification, cause-analysis workflow, official-calendar scheduling, and the rest of Task 18 open.

- [x] **Step 1: Reconcile project documentation**

Add the approved design and implementation plan to `CONTEXT.md` sources of truth. Update `STATUS.md` with the delivered fields, services, exact verification counts, remaining production blockers, and the next bounded work-order task. In the backlog, mark only this repair-details slice complete and preserve every wider Task 18 checkbox that remains unimplemented.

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

Initialize a disposable PostgreSQL 16 cluster outside the repository, apply all migrations through `workorders.0003_repairdetails`, and run:

`env DEBUG=true ALLOWED_HOSTS=testserver,example.test,localhost DB_NAME=tpm_test DB_USER=tpm_test DB_PASSWORD= DB_HOST=127.0.0.1 DB_PORT=<temporary-port> uv run python manage.py test --settings=config.settings --verbosity 2`

Expected: PASS with the same test count as SQLite. Stop and remove the disposable cluster after recording evidence.

- [x] **Step 5: Commit Task 4**

```bash
git add CONTEXT.md STATUS.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md docs/superpowers/plans/2026-12-02-repair-work-order-details.md
git commit -m "docs: record repair details delivery"
```

