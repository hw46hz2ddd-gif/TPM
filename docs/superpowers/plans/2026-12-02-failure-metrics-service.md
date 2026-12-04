# Task 19A Failure Metrics Service Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver a reusable internal read-only service that reports valid failure counts, unplanned downtime, missing downtime data, unattributed failures, and auditable event details for a half-open datetime window.

**Architecture:** Put all failure-metric selection and normalization in `apps/workorders/services/metrics.py`. The service reads existing `WorkOrder` and `RepairDetails` models, maps each qualifying order to immutable result objects, and derives aggregates from those same normalized rows. No UI, API, export, migration, or production-data workflow is added.

**Tech Stack:** Python 3.12, Django 5.2 ORM, `dataclasses`, `datetime`, Django `TestCase`, in-memory SQLite test settings.

**Spec:** `docs/superpowers/specs/2026-12-02-failure-metrics-service-design.md`

## Global Constraints

- Follow repository `AGENTS.md`, `CONTEXT.md`, and `STATUS.md`.
- Preserve the existing public behavior and all unrelated user changes.
- Use test-driven development for every behavior slice: observe RED, add the minimum implementation, observe GREEN.
- Treat the window as `[period_start, period_end)`.
- Only `occurrence_status=unknown` may fall back to `discovered_at`.
- Never fall back from `occurrence_status=unrecorded` to discovery, report, or create time.
- Never zero-fill missing downtime or explicit `not_stopped` data.
- Keep Task 5 as the primary external-input blocker and Task 19 overall unchecked.
- Do not add migrations, pages, routes, APIs, exports, permissions, production data, MES integration, or production calendars.

## Review Focus

Every implementation/review pass must explicitly check these five risks:

1. Open valid failures are counted while withdrawn and non-valid classifications are excluded.
2. Unknown occurrence uses discovery time, but unrecorded occurrence stays unattributed.
3. Boundary events obey `[start, end)` exactly.
4. `not_stopped` remains distinct from missing production-impact data.
5. Aggregates are derived from the returned normalized rows and cannot drift from detail output.

---

### Task 1: Implement the Failure Metrics Service with TDD

**Files:**

- Create: `apps/workorders/services/metrics.py`
- Create: `apps/workorders/tests/test_metrics.py`
- Inspect only unless a test proves otherwise: `apps/workorders/models.py`

**Interfaces:**

- Consumes: `WorkOrder`, `RepairDetails`, `WorkOrderClassification`, and related `Asset` fields from the existing Django models.
- Produces: `query_failure_metrics(*, period_start: datetime, period_end: datetime, asset_id: UUID | None = None, production_line: str | None = None) -> FailureMetricsReport`, plus `DowntimeDataStatus`, `FailureEventMetric`, and `FailureMetricsReport` exactly as defined in the spec.

- [ ] **Step 1: Establish the current workorders baseline**

Run:

```bash
env DEBUG=true uv run python manage.py test apps.workorders.tests --settings=config.test_settings --verbosity 1
```

Expected: all existing workorders tests pass before the new test module exists.

If this fails, stop and diagnose the pre-existing failure before implementing the slice.

- [ ] **Step 2: Write failing validation and occurrence-attribution tests**

Create `apps/workorders/tests/test_metrics.py` with shared factories that produce the minimum valid Asset, WorkOrder, classification, and RepairDetails state. Add focused tests for:

1. `test_rejects_naive_or_non_increasing_periods`
   - naive start rejected;
   - naive end rejected;
   - equal or reversed endpoints rejected.
2. `test_known_occurrence_uses_occurred_at_and_half_open_boundary`
   - event at start included;
   - event at end excluded.
3. `test_unknown_occurrence_uses_discovered_at_but_unrecorded_is_unattributed`
   - unknown occurrence uses discovery time;
   - unknown occurrence without discovery time is unattributed;
   - unrecorded occurrence remains unattributed even when discovery/report/create times exist.

Import the proposed public types and `query_failure_metrics` from `apps.workorders.services.metrics`.

Run the three tests individually:

```bash
env DEBUG=true uv run python manage.py test \
  apps.workorders.tests.test_metrics.FailureMetricsTests.test_rejects_naive_or_non_increasing_periods \
  apps.workorders.tests.test_metrics.FailureMetricsTests.test_known_occurrence_uses_occurred_at_and_half_open_boundary \
  apps.workorders.tests.test_metrics.FailureMetricsTests.test_unknown_occurrence_uses_discovered_at_but_unrecorded_is_unattributed \
  --settings=config.test_settings --verbosity 2
```

Expected RED: import failure because `apps.workorders.services.metrics` does not exist, or assertion failures after the minimal module is introduced.

- [ ] **Step 3: Implement parameter validation and event-time normalization**

Create `apps/workorders/services/metrics.py` with:

- `DowntimeDataStatus(StrEnum)`;
- frozen, slotted `FailureEventMetric`;
- frozen, slotted `FailureMetricsReport`;
- private helpers for period validation, event-time selection, and stable sorting;
- `query_failure_metrics(...)` with the exact signature from the design spec.

Minimum implementation for this cycle:

- validate timezone awareness and strict endpoint order;
- start from `WorkOrder.objects` with exact conditions `order_type=WorkOrder.OrderType.REPAIR`, `classification__event_classification=WorkOrderClassification.EventClassification.VALID_FAILURE`, and exclusion of `status=WorkOrder.Status.WITHDRAWN`;
- prefetch/select related Asset and RepairDetails data without adding writes;
- map `known` to `occurred_at`;
- map `unknown` to `discovered_at`;
- map missing details and `unrecorded` occurrence to `event_at=None`;
- defensively map inconsistent known-without-time legacy data to `event_at=None`, without trying to persist a fixture that violates current database constraints;
- partition normalized rows into in-window and unattributed tuples;
- return zero/empty downtime aggregates temporarily where the next TDD cycle will refine them.

Run the same three tests.

Expected GREEN: validation, half-open attribution, and unattributed behavior pass.

- [ ] **Step 4: Write failing classification, status, and filter tests**

Add tests:

1. `test_counts_open_valid_failure_and_excludes_withdrawn_order`
2. `test_excludes_duplicate_misreport_planned_maintenance_and_rectification`
   - represent duplicate and misreport rows with `EventClassification.EXCLUDED` plus existing reasons such as `ExclusionReason.DUPLICATE`, `NO_FAULT_REPRODUCED`, and `DATA_ENTRY_ERROR`;
   - include inconsistent legacy maintenance/rectification rows labeled `VALID_FAILURE` to prove the order-type filter.
3. `test_filters_by_asset_and_production_line_exactly`
4. `test_combines_asset_and_production_line_filters_for_attributed_and_unattributed_rows`

The fixtures must include at least one open valid failure and one closed valid failure so the test proves lifecycle status is not being mistaken for classification.

Run only these four tests:

```bash
env DEBUG=true uv run python manage.py test \
  apps.workorders.tests.test_metrics.FailureMetricsTests.test_counts_open_valid_failure_and_excludes_withdrawn_order \
  apps.workorders.tests.test_metrics.FailureMetricsTests.test_excludes_duplicate_misreport_planned_maintenance_and_rectification \
  apps.workorders.tests.test_metrics.FailureMetricsTests.test_filters_by_asset_and_production_line_exactly \
  apps.workorders.tests.test_metrics.FailureMetricsTests.test_combines_asset_and_production_line_filters_for_attributed_and_unattributed_rows \
  --settings=config.test_settings --verbosity 2
```

Expected RED: at least the filter assertions fail until optional filters are implemented completely.

- [ ] **Step 5: Implement exact filters and stable detail rows**

Extend `query_failure_metrics(...)` to:

- apply exact `asset_id` and `production_line` filters before partitioning;
- apply both filters conjunctively when both are supplied;
- include open and closed valid repair failures;
- exclude withdrawn rows and all non-valid classifications;
- exclude maintenance and rectification work orders even if inconsistent legacy data labels them `valid_failure`;
- populate asset code, production line, work-order status, and IDs in each detail row;
- sort attributed rows by `(event_at, work_order_id)` and unattributed rows by `work_order_id`;
- derive `valid_failure_count` and `unattributed_failure_count` from the final tuples.

The tests must assert `valid_failure_count == len(events)` and `unattributed_failure_count == len(unattributed_events)` after filtering.

Run the four new tests, then rerun the first three.

Expected GREEN: all seven tests pass.

- [ ] **Step 6: Write failing downtime-state and aggregate tests**

Add tests:

1. `test_sums_complete_stopped_durations_from_window_events`
   - two complete stopped failures sum correctly;
   - an unattributed failure with complete stop timestamps does not affect the window aggregate.
2. `test_not_stopped_is_distinct_from_missing_and_is_not_zero_filled`
   - explicit not-stopped row has `downtime_duration is None` and `NOT_STOPPED`;
   - it is not counted as missing.
3. `test_missing_or_incomplete_production_impact_is_reported_without_zero_fill`
   - a valid repair failure without `RepairDetails` is `MISSING` and unattributed;
   - unrecorded production impact on an attributed failure is `MISSING`;
   - the attributed row has `downtime_duration is None` and increments the window missing count;
   - the unattributed row remains outside window aggregates.

Also assert that returned dataclasses are immutable and event tuples preserve the specified stable order.
Assert that total and missing-count aggregates can be recomputed from the returned `events` tuple without consulting any hidden row set.

Run only the three tests:

```bash
env DEBUG=true uv run python manage.py test \
  apps.workorders.tests.test_metrics.FailureMetricsTests.test_sums_complete_stopped_durations_from_window_events \
  apps.workorders.tests.test_metrics.FailureMetricsTests.test_not_stopped_is_distinct_from_missing_and_is_not_zero_filled \
  apps.workorders.tests.test_metrics.FailureMetricsTests.test_missing_or_incomplete_production_impact_is_reported_without_zero_fill \
  --settings=config.test_settings --verbosity 2
```

Expected RED: placeholder downtime status and aggregates do not satisfy the assertions.

- [ ] **Step 7: Implement downtime normalization and aggregation**

Add a private downtime-normalization helper with these exact outcomes:

- stopped + both timestamps: `COMPLETE`, duration `recovered_at - stopped_at`;
- explicit not-stopped: `NOT_STOPPED`, duration `None`;
- missing details, unrecorded impact, or defensively detected incomplete stopped timestamps: `MISSING`, duration `None`.

Then:

- calculate downtime state for every returned detail row;
- sum only `COMPLETE` durations in `events`;
- count only `MISSING` rows in `events`;
- do not include `unattributed_events` in window aggregates;
- keep `None` for all non-computable durations.

Run the three downtime tests, then the entire new module:

```bash
env DEBUG=true uv run python manage.py test \
  apps.workorders.tests.test_metrics \
  --settings=config.test_settings --verbosity 2
```

Expected GREEN: all Task 19A tests pass.

- [ ] **Step 8: Run the workorders regression suite**

Run:

```bash
env DEBUG=true uv run python manage.py test apps.workorders.tests --settings=config.test_settings --verbosity 1
```

Expected: all workorders tests pass.

- [ ] **Step 9: Review Task 1 against the five review risks**

Inspect the diff and explicitly verify:

- open vs withdrawn behavior;
- unknown vs unrecorded occurrence behavior;
- `[start, end)` comparisons;
- not-stopped vs missing behavior;
- summary/detail consistency.

Run:

```bash
git diff --check
git diff -- apps/workorders/services/metrics.py apps/workorders/tests/test_metrics.py
```

Fix any defect and rerun the focused module plus workorders suite.

- [ ] **Step 10: Commit Task 1**

```bash
git add apps/workorders/services/metrics.py apps/workorders/tests/test_metrics.py \
  docs/superpowers/specs/2026-12-02-failure-metrics-service-design.md \
  docs/superpowers/plans/2026-12-02-failure-metrics-service.md
git commit -m "feat: add valid failure metrics service"
```

---

### Task 2: Record the Partial Delivery and Verify the Repository

**Files:**

- Modify: `CONTEXT.md`
- Modify: `STATUS.md`
- Modify: `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`
- Create: `docs/handoffs/2026-12-02-failure-metrics-service-handoff.md`

**Interfaces:**

- Consumes: the completed `query_failure_metrics(...) -> FailureMetricsReport` implementation and fresh verification output from Task 1.
- Produces: durable project context, current delivery status, a Task 19A backlog progress record, and `docs/handoffs/2026-12-02-failure-metrics-service-handoff.md` for the next session.

- [ ] **Step 1: Update durable project context**

In `CONTEXT.md`, add only durable facts:

- the failure-metrics service location and public query contract;
- half-open attribution and explicit unknown/unrecorded distinction;
- downtime status semantics and no-zero-fill rule;
- confirmation that the service is internal/read-only and has no UI/API/export.

Do not add transient test counts or session narrative to `CONTEXT.md`.

- [ ] **Step 2: Update current status**

In `STATUS.md`:

- record Task 19A as delivered with exact scope;
- record exact verification commands and fresh results;
- keep Task 19 overall open;
- keep Task 5 as the primary input blocker;
- identify the next bounded decision or unblocked slice.

- [ ] **Step 3: Update the backlog without overstating completion**

In `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`:

- add a Task 19A sub-entry or progress note for the internal service;
- mark only that sub-entry complete;
- leave the parent Task 19 checkbox unchecked;
- preserve Task 5 ordering/blocker language;
- avoid claiming dashboard, export, API, production-data integration, or calendar support.

- [ ] **Step 4: Create the handoff document**

Create `docs/handoffs/2026-12-02-failure-metrics-service-handoff.md` containing:

- delivered behavior and non-goals;
- service interface and key semantics;
- changed files;
- exact verification commands/results;
- known limitations and remaining risks;
- Task 5 blocker state;
- recommended next action.

- [ ] **Step 5: Run complete verification**

Run these finite checks in order:

```bash
env DEBUG=true uv run python manage.py test apps.workorders.tests.test_metrics --settings=config.test_settings --verbosity 2
env DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 1
env DEBUG=true uv run python manage.py check
env DEBUG=true uv run python manage.py makemigrations --check --dry-run
./scripts/codex-check
git diff --check
git status --short
```

Expected:

- focused metrics tests pass;
- full suite passes with zero failures/errors;
- Django system check reports no issues;
- migration check reports no changes;
- `codex-check: PASS`;
- diff check is clean;
- status shows only intended Task 19A documentation changes before commit.

If any check fails, treat it as an open issue: fix it and rerun the affected focused check plus all checks after it.

- [ ] **Step 6: Final self-review**

Review the full branch diff from the Task 19A starting point:

```bash
git diff HEAD~1 --stat
git diff HEAD~1
```

Confirm:

- implementation matches the approved design spec;
- tests exercise behavior rather than mirroring private helpers;
- no unrelated files or migrations were added;
- docs do not claim Task 19 is complete;
- verification results in `STATUS.md` and the handoff match the latest command output.

- [ ] **Step 7: Commit Task 2**

```bash
git add CONTEXT.md STATUS.md \
  docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md \
  docs/handoffs/2026-12-02-failure-metrics-service-handoff.md
git commit -m "docs: record failure metrics delivery"
```

- [ ] **Step 8: Final branch state check**

Run:

```bash
git status --short --branch
git log -2 --oneline
```

Expected: clean branch with the implementation commit followed by the documentation commit. Do not push or merge unless the user explicitly selects that finishing action.
