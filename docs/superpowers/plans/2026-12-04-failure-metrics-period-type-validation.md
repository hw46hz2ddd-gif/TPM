# Failure Metrics Period Type Validation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make non-`datetime` failure-metrics period endpoints raise `ValueError` through an explicit service validation boundary.

**Architecture:** Keep validation inside the existing `_validate_period` helper. Add one table-driven Django test that exercises representative invalid values in both endpoint positions, then add a minimal `isinstance(..., datetime)` guard before the existing awareness and UTC-ordering checks.

**Tech Stack:** Python 3.12, Django 5.2 LTS, Django `TestCase`, `uv`

**Spec:** `docs/superpowers/specs/2026-12-04-failure-metrics-period-type-validation-design.md`

## Global Constraints

- Preserve the `query_failure_metrics` signature and all existing timezone-aware, half-open interval, UTC comparison, filtering, and aggregation behavior.
- Add no dependency, model, migration, page, API, export, permission, identity, MES, production-data, or deployment change.
- Keep Task 5 and Task 19 overall open; keep Symphony Issue #2 blocked and do not mutate GitHub, push, merge, or deploy.
- Use TDD: capture RED against the current implementation before adding the production guard.

## Review Focus

- `period_start=None` must raise `ValueError`, with a valid `period_end` left untouched.
- `period_end=None` must raise `ValueError`, with a valid `period_start` left untouched.
- String values in either endpoint position must raise `ValueError`.
- `datetime.date` values in either endpoint position must raise `ValueError` rather than being treated as datetimes.
- Integer values in either endpoint position must raise `ValueError`.

---

### Task 1: Enforce the period endpoint type contract

**Files:**
- Modify: `apps/workorders/tests/test_metrics.py:1-90`
- Modify: `apps/workorders/services/metrics.py:36-50`
- Modify: `STATUS.md`
- Modify: `docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md`
- Modify: `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`

**Interfaces:**
- Consumes: `query_failure_metrics(*, period_start: datetime, period_end: datetime, asset_id: UUID | None = None, production_line: str | None = None) -> FailureMetricsReport`
- Produces: the same public signature and report type, with the added contract that either non-`datetime` endpoint raises `ValueError` before awareness or ordering validation.

- [ ] **Step 1: Write the failing regression test**

In `apps/workorders/tests/test_metrics.py`, import `date` from `datetime` and add this test to `FailureMetricsTests`:

```python
def test_rejects_non_datetime_period_endpoints(self):
    invalid_values = (None, "2026-12-01", date(2026, 12, 1), 0)

    for field_name in ("period_start", "period_end"):
        for invalid_value in invalid_values:
            with self.subTest(field_name=field_name, invalid_value=invalid_value):
                values = {
                    "period_start": self.period_start,
                    "period_end": self.period_end,
                    field_name: invalid_value,
                }
                with self.assertRaises(ValueError):
                    query_failure_metrics(**values)
```

- [ ] **Step 2: Run the new test and capture RED**

Run:

```bash
DEBUG=true uv run python manage.py test apps.workorders.tests.test_metrics.FailureMetricsTests.test_rejects_non_datetime_period_endpoints --settings=config.test_settings --verbosity 2
```

Expected: FAIL/ERROR because at least one invalid input leaks `AttributeError` from the current `timezone.is_aware()` call instead of raising `ValueError`.

- [ ] **Step 3: Add the explicit type guard**

At the start of `_validate_period(period_start: datetime, period_end: datetime) -> tuple[datetime, datetime]` in `apps/workorders/services/metrics.py`, require both inputs to satisfy `isinstance(value, datetime)`. Raise:

```python
ValueError("period_start and period_end must be datetime instances")
```

Then leave the existing timezone-awareness and UTC-ordering checks unchanged.

- [ ] **Step 4: Run the new test and verify GREEN**

Run the Step 2 command again.

Expected: PASS (`Ran 1 test`, `OK`).

- [ ] **Step 5: Run the complete metrics test module**

Run:

```bash
DEBUG=true uv run python manage.py test apps.workorders.tests.test_metrics --settings=config.test_settings --verbosity 1
```

Expected: PASS (`Ran 13 tests`, `OK`).

- [ ] **Step 6: Run the full SQLite suite**

Run:

```bash
DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 1
```

Expected: PASS (`Ran 173 tests`, `OK`).

- [ ] **Step 7: Run the Django system check**

Run:

```bash
DEBUG=true uv run python manage.py check
```

Expected: `System check identified no issues`.

- [ ] **Step 8: Run the migration drift check**

Run:

```bash
DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings
```

Expected: `No changes detected`.

- [ ] **Step 9: Reconcile project status and checklists**

Update all three project records from the verified evidence:

- `STATUS.md`: record the explicit type guard, 13 metrics tests, 173 full tests, and keep Task 5, Task 19 overall, production readiness, and Issue #2 open or blocked.
- `docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md`: mark the P2 non-`datetime` item complete, change the 20-item summary to 11 complete / 9 open, and keep the P3 end-to-end trial item open.
- `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`: add the completed type-validation slice to current progress and the near-term checklist without marking Task 19 overall complete.

- [ ] **Step 10: Run the repository structure check**

Run:

```bash
./scripts/codex-check
```

Expected: `codex-check: PASS`.

- [ ] **Step 11: Run the diff whitespace check**

Run:

```bash
git diff --check
```

Expected: no output and exit 0.

- [ ] **Step 12: Review the bounded diff**

Run:

```bash
git diff -- apps/workorders/services/metrics.py apps/workorders/tests/test_metrics.py STATUS.md docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md
git status --short
```

Expected: only the two implementation/test files and three status/checklist files are modified; no product surface beyond the explicit validation contract changes.

- [ ] **Step 13: Commit the completed slice locally**

```bash
git add apps/workorders/services/metrics.py apps/workorders/tests/test_metrics.py STATUS.md docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md
git commit -m "fix: validate failure metric period types"
```

Expected: one local commit containing the complete bounded slice; no push, merge, deployment, GitHub mutation, or Symphony execution.
