# Work Order Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver the reusable core work-order models and transactional state-transition service for maintenance, repair, and rectification orders.

**Architecture:** Add a focused `apps.workorders` Django app. Models and database constraints hold current state and append-only state events; `apps.workorders.services.transitions` is the only business write path and uses `transaction.atomic()` plus `select_for_update()` so state changes and audit events commit together.

**Tech Stack:** Python 3.12, Django 5.2 LTS, PostgreSQL 16 production baseline, SQLite test settings, uv.

**Spec:** `docs/superpowers/specs/2026-12-01-work-order-core-design.md`

## Global Constraints

- Do not add production dependencies or a third-party state-machine package.
- Keep this slice inside `apps.workorders`; it may depend only on `apps.assets.Asset`, `settings.AUTH_USER_MODEL`, and Django.
- Support exactly three order types: `maintenance`, `repair`, and `rectification`.
- Support exactly five states: `pending`, `in_progress`, `awaiting_acceptance`, `closed`, and `withdrawn`.
- The only legal non-creation edges are pending→in progress, pending→withdrawn, in progress→awaiting acceptance, in progress→withdrawn, awaiting acceptance→in progress, and awaiting acceptance→closed.
- Closed and withdrawn are terminal; self-transitions are invalid.
- Return and withdrawal reasons are stripped and must remain non-empty.
- `execution_completed_at` and foreman acceptance (`accepted_at`/`accepted_by`) remain separate.
- A failed transition writes neither a partial work-order update nor a state event.
- Do not implement MES, notification scheduling, role authorization, real user-directory mapping, work-order pages/APIs, maintenance-plan triggering, or repair-specific fields in this slice.
- Product behavior follows strict TDD: every production behavior first has a focused test that is observed failing for the expected missing capability.

## Review Focus

- Unknown order types or target states must raise the domain exception and leave the database unchanged — Tasks 2 and 3 test invalid enum values.
- Empty and whitespace-only return/withdrawal reasons must be rejected, while stored reasons are trimmed — Task 3 tests all three cases.
- Deleting a user referenced by an event or final acceptance must be blocked rather than erase audit identity — Tasks 1 and 3 test `PROTECT` behavior.
- Duplicate, self, stale-revision, and terminal transitions must not create extra events — Task 3 tests the complete illegal-edge matrix, repeated calls, and return/resubmit version changes.
- If event persistence fails after the work order is changed in memory, the complete database transaction must roll back — Task 3 injects an event-write failure before implementing transitions and asserts unchanged state, timestamps, and event count.

---

### Task 1: Work-Order Models and Database Constraints

**Files:**
- Create: `apps/workorders/__init__.py`
- Create: `apps/workorders/apps.py`
- Create: `apps/workorders/models.py`
- Create: `apps/workorders/migrations/__init__.py`
- Create: `apps/workorders/migrations/0001_initial.py`
- Create: `apps/workorders/migrations/0002_workorder_state_version.py`
- Create: `apps/workorders/tests/__init__.py`
- Create: `apps/workorders/tests/test_models.py`
- Modify: `config/settings.py`

**Interfaces:**
- Consumes: `apps.assets.models.Asset`; `settings.AUTH_USER_MODEL`.
- Produces: `WorkOrder.OrderType` with values `maintenance`, `repair`, `rectification`.
- Produces: `WorkOrder.Status` with values `pending`, `in_progress`, `awaiting_acceptance`, `closed`, `withdrawn`.
- Produces: `WorkOrder` with UUID `id`, protected `asset`, 20-character `order_type`, 24-character `status`, non-negative `state_version`, nullable `execution_completed_at`, nullable protected `accepted_by`, nullable `accepted_at`, `created_at`, and `updated_at`.
- Produces: `WorkOrderStateEvent` with UUID `id`, `work_order`, 24-character blank-allowed `from_status`, 24-character `to_status`, nullable protected `actor`, stripped-or-blank text `reason`, nullable `execution_completed_at`, and `occurred_at`. Its `save()` strips `reason` before persistence.
- Produces named work-order constraints `workorders_order_type_valid`, `workorders_status_valid`, `workorders_execution_completion_required`, and `workorders_acceptance_matches_closed`.
- Produces named event constraints `workorders_event_transition_valid`, `workorders_event_reason_required`, and `workorders_event_actor_required`.

- [x] **Step 1: Write failing model-shape and constraint tests**

In `WorkOrderModelTests` and `WorkOrderStateEventModelTests`, add tests named:

- `test_work_order_defaults_to_pending_with_uuid_and_timestamps`
- `test_work_order_exposes_exact_order_type_and_status_values`
- `test_work_order_rejects_unknown_order_type_or_status`
- `test_work_order_protects_asset_from_deletion`
- `test_awaiting_acceptance_and_closed_require_execution_completion`
- `test_closed_requires_acceptance_actor_and_time_together`
- `test_non_closed_states_reject_acceptance_actor_or_time`
- `test_state_event_rejects_unknown_or_disallowed_edges`
- `test_state_event_requires_reason_for_return_and_withdrawal`
- `test_state_event_requires_actor_for_non_creation_events`
- `test_state_event_protects_actor_from_deletion`

Use `Asset.objects.create(...)` and `get_user_model().objects.create_user(...)` fixtures. For database constraint assertions, wrap each invalid insert in its own `transaction.atomic()` and assert `IntegrityError`.

- [x] **Step 2: Run the focused model tests and verify RED**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.workorders.tests.test_models --verbosity 2`

Expected: FAIL because `apps.workorders` and its models do not exist.

- [x] **Step 3: Implement the models and register the app**

Implement the exact fields/enums/constraints in the Interfaces block. Use `models.PROTECT` for `asset`, `actor`, and `accepted_by`; use `models.CASCADE` only from state events to their owning work order. Order events by `occurred_at`, then primary key. Register `apps.workorders.apps.WorkOrdersConfig` in `INSTALLED_APPS`.

- [x] **Step 4: Generate the initial migration**

Run: `DEBUG=true uv run python manage.py makemigrations workorders --settings=config.test_settings`

Expected: creates only `apps/workorders/migrations/0001_initial.py` with the two models and named constraints from this task.

- [x] **Step 5: Run focused tests and migration drift check**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.workorders.tests.test_models --verbosity 2`

Expected: PASS; all model and database-constraint tests pass.

Run: `DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings`

Expected: PASS with `No changes detected`.

- [x] **Step 6: Commit Task 1**

```bash
git add apps/workorders config/settings.py
git commit -m "feat: add core work order models"
```

### Task 2: Transactional Work-Order Creation

**Files:**
- Create: `apps/workorders/services/__init__.py`
- Create: `apps/workorders/services/transitions.py`
- Create: `apps/workorders/tests/test_transitions.py`

**Interfaces:**
- Consumes: `WorkOrder`, `WorkOrderStateEvent`, `Asset`, and `AbstractBaseUser` from Task 1.
- Produces: `InvalidWorkOrderTransition(ValueError)` for every rejected creation/transition request.
- Produces: `create_work_order(*, asset: Asset, order_type: str, actor: AbstractBaseUser | None = None, occurred_at: datetime | None = None) -> WorkOrder`.
- `create_work_order` validates `order_type`, creates a pending order, and appends one event with `from_status=""`, `to_status="pending"`, the supplied user or `None` for system creation, blank reason, and one resolved event timestamp, all in one transaction.

- [x] **Step 1: Write failing creation-service tests**

In `WorkOrderCreationTests`, add tests named:

- `test_create_work_order_supports_each_order_type_and_records_creation_event`
- `test_create_work_order_accepts_system_actor`
- `test_create_work_order_uses_supplied_event_time`
- `test_create_work_order_rejects_unknown_order_type_without_writes`

Assert the exact event count and fields, not merely that an event exists.

- [x] **Step 2: Run creation tests and verify RED**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.workorders.tests.test_transitions.WorkOrderCreationTests --verbosity 2`

Expected: FAIL because the transition service does not exist.

- [x] **Step 3: Implement `InvalidWorkOrderTransition` and `create_work_order`**

Resolve `occurred_at` once with `timezone.now()` when omitted. Validate the order type before opening writes. Create the order and creation event inside one `transaction.atomic()` block.

- [x] **Step 4: Run creation tests and verify GREEN**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.workorders.tests.test_transitions.WorkOrderCreationTests --verbosity 2`

Expected: PASS; all creation tests pass.

- [x] **Step 5: Commit Task 2**

```bash
git add apps/workorders/services apps/workorders/tests/test_transitions.py
git commit -m "feat: add transactional work order creation"
```

### Task 3: State-Transition Service and Audit Events

**Files:**
- Modify: `apps/workorders/services/transitions.py`
- Modify: `apps/workorders/tests/test_transitions.py`

**Interfaces:**
- Consumes: Task 2's exception and creation service.
- Produces: `transition_work_order(*, work_order_id: UUID, to_status: str, actor: AbstractBaseUser | None, expected_state_version: int, reason: str = "", execution_completed_at: datetime | None = None, occurred_at: datetime | None = None) -> WorkOrder`.
- Uses `transaction.atomic()` and `WorkOrder.objects.select_for_update().get(pk=work_order_id)` before validating against the persisted current state and required caller-observed state version; increments that version with every successful transition.
- Strips `reason`; rejects `actor=None` for every transition; rejects unknown/self/disallowed targets; requires reason for withdrawal/return; requires `execution_completed_at` for submission.
- On return, preserves the current execution completion. On resubmission, replaces it with the newly supplied value and records that value on the event.
- On close, preserves execution completion, writes `accepted_by=actor`, sets `accepted_at` to the single resolved event time, and records the same time in the close event.

- [x] **Step 1: Write all failing transition and rejection tests**

In `WorkOrderTransitionBehaviorTests`, add tests named:

- `test_pending_can_start_and_records_actor_and_event_time`
- `test_pending_and_in_progress_can_withdraw_with_trimmed_reason`
- `test_in_progress_can_submit_with_execution_completion_snapshot`
- `test_awaiting_acceptance_can_return_and_preserves_execution_completion`
- `test_resubmission_replaces_execution_completion_and_preserves_event_history`
- `test_awaiting_acceptance_can_close_with_separate_acceptance_fields`
- `test_event_write_failure_rolls_back_work_order_state_and_timestamps`

For each normal transition test, assert the refreshed order and the newly appended event's exact before/after state, actor, timestamp, reason, and execution snapshot. For the rollback test, create an in-progress order, patch only `WorkOrderStateEvent.objects.create` to raise `IntegrityError` during submission, and assert after `refresh_from_db()` that status and execution completion are unchanged and no new event exists.

In `WorkOrderTransitionRejectionTests`, add tests named:

- `test_transition_rejects_unknown_target_without_writes`
- `test_transition_rejects_missing_actor_without_writes`
- `test_transition_rejects_every_disallowed_and_self_edge_without_writes`
- `test_return_and_withdraw_reject_missing_empty_and_whitespace_reason`
- `test_submit_rejects_missing_execution_completion`
- `test_repeated_and_terminal_transitions_do_not_append_events`
- `test_accepted_user_is_protected_from_deletion`

The complete edge-matrix test must cover every pair of the five states not present in Global Constraints, including same-state pairs. Build valid source-state fixtures with the timestamps required by Task 1 constraints, then assert state, timestamps, and event count are unchanged after each rejection.

- [x] **Step 2: Run all transition-behavior tests and verify RED**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.workorders.tests.test_transitions.WorkOrderTransitionBehaviorTests apps.workorders.tests.test_transitions.WorkOrderTransitionRejectionTests --verbosity 2`

Expected: FAIL because `transition_work_order` does not exist; every legal, rejection, and rollback behavior is red before implementation.

- [x] **Step 3: Implement `transition_work_order` and all validation paths**

Define one immutable allowed-edge mapping inside `transitions.py`. Raise `InvalidWorkOrderTransition` before changing fields whenever actor, target, edge, reason, or execution completion is invalid. Preserve `WorkOrder.DoesNotExist` when the requested UUID is absent; missing-record handling belongs to the later page/API layer. Resolve the event time once per call. Apply only the timestamp changes specified in Interfaces; then save the work order and append one event inside the same locked `transaction.atomic()` block. Do not catch `IntegrityError` or add compensating writes.

- [x] **Step 4: Run all transition tests and verify GREEN**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.workorders.tests.test_transitions --verbosity 2`

Expected: PASS; creation, every legal edge, rejection matrix, audit protection, and rollback behavior pass.

- [x] **Step 5: Commit Task 3**

```bash
git add apps/workorders/services/transitions.py apps/workorders/tests/test_transitions.py
git commit -m "feat: enforce work order state transitions"
```

### Task 4: Project Reconciliation and Full Verification

**Files:**
- Modify: `CONTEXT.md`
- Modify: `STATUS.md`
- Modify: `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`
- Modify: `docs/superpowers/plans/2026-12-01-work-order-core.md`

**Interfaces:**
- Consumes: all Task 1–3 public interfaces.
- Records Task 18A as implemented without marking repair-specific fields, permissions, notifications, MES, pages, deployment, or the rest of Task 18 complete.
- Updates the next bounded task to the repair-specific work-order fields and submission/closure validation from Task 18, subject to the existing backlog order and blockers.

- [x] **Step 1: Run all work-order tests**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.workorders.tests --verbosity 2`

Expected: PASS; all model, creation, transition, rejection, and rollback tests pass.

- [x] **Step 2: Reconcile project documentation**

Update `CONTEXT.md` source-of-truth references with the approved design and this plan. Update `STATUS.md` with the implemented slice, exact verification count, open production blockers, and next bounded task. Mark only Task 18A complete in the backlog; leave all wider Task 18 and project tasks open. Check off this plan's steps only after their commands produced the expected result.

- [x] **Step 3: Run the complete Django suite**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 2`

Expected: PASS with zero failures; report the exact test count from fresh output.

- [x] **Step 4: Run Django and repository checks**

Run: `DEBUG=true uv run python manage.py check`

Expected: `System check identified no issues (0 silenced).`

Run: `DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings`

Expected: `No changes detected`.

Run: `git diff --check`

Expected: exit 0 with no output.

Run: `./scripts/codex-check`

Expected: `codex-check: PASS`.

- [x] **Step 5: Commit Task 4**

```bash
git add CONTEXT.md STATUS.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md docs/superpowers/plans/2026-12-01-work-order-core.md docs/superpowers/specs/2026-12-01-work-order-core-design.md
git commit -m "docs: record work order core delivery"
```
