# Failure Metrics Period Type Validation Design

**Date:** 2026-12-04
**Status:** Draft for approval

## Intent

Make the internal failure-metrics service reject non-`datetime` period endpoints through its documented `ValueError` validation boundary. Today such values reach `django.utils.timezone.is_aware()` and may leak `AttributeError` instead.

## Goals

- Require both `period_start` and `period_end` to be `datetime` instances.
- Raise `ValueError` before awareness or ordering checks when either endpoint has another type.
- Preserve the current timezone-aware, half-open interval, UTC instant comparison, filtering, and aggregation behavior.
- Add one focused regression test method so the metrics suite grows from 12 to 13 tests.

## Non-goals

- Changing failure statistics, filters, models, migrations, pages, APIs, exports, permissions, or production data handling.
- Implementing Task 5 identity decisions or any other Task 19 surface.
- Resuming Symphony Issue #2, changing GitHub state, pushing, merging, or deploying.

## Approaches

### Selected: explicit type guard

At the start of `_validate_period`, check both endpoints with `isinstance(value, datetime)`. If either check fails, raise `ValueError` with a stable message naming both parameters. Continue through the existing timezone-awareness and UTC-ordering validation only after this guard passes.

This keeps the service contract visible and prevents unrelated low-level exceptions from defining public behavior.

### Rejected: exception translation

Calling `timezone.is_aware()` first and translating its `AttributeError` or `TypeError` would be a smaller textual change, but it could hide unrelated defects and couple validation behavior to a framework helper's implementation.

## Test design

Add one table-driven test method in `FailureMetricsTests`. For each representative invalid value—`None`, a string, a `date`, and an integer—pass it once as `period_start` and once as `period_end`, keeping the other endpoint valid. Every subcase must raise `ValueError` rather than leaking `AttributeError` or `TypeError`.

The new test must be observed failing before the production guard is added, then passing afterward. Existing naive-datetime, non-increasing-window, repeated-hour, filtering, and aggregation tests remain unchanged.

## Completion criteria

- RED evidence: the new focused test fails against the current implementation because at least one non-`datetime` input leaks a non-`ValueError` exception.
- GREEN evidence: the explicit guard makes all new subcases raise `ValueError`.
- Metrics tests pass 13/13.
- Full SQLite suite passes 173/173.
- Django system check, migration drift check, `./scripts/codex-check`, and `git diff --check` pass.
- `STATUS.md`, the continuation handoff, and the backlog checklist record the P2 item as complete while Task 5, Task 19 overall, and Symphony Issue #2 remain open or blocked as applicable.
