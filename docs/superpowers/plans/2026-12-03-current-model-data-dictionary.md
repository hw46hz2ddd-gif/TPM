# Current Model Data Dictionary Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver an auditable current-state data dictionary for the seven implemented asset/import/work-order models and synchronize project status without implying that the remaining Task 7 models are complete.

**Architecture:** Add one Markdown baseline under `docs/data-dictionary` whose facts come from current migrations, models, services, and tests in that order. Keep future responsibility, risk, plan, MES, inspection, notification, and general-audit structures in an explicit “not implemented” boundary, then update project guidance to reference the delivered baseline while Task 7 remains partial.

**Tech Stack:** Markdown, Django 5.2 model metadata, repository document checks, `rg`, Git diff validation

**Spec:** `docs/superpowers/specs/2026-12-03-current-model-data-dictionary-design.md`

## Global Constraints

- Do not add or modify Django models, migrations, database tables, fields, indexes, constraints, dependencies, services, pages, or APIs.
- Document only the seven models currently present in `apps.assets.models` and `apps.workorders.models`.
- Treat applied migrations as the source for schema history and data backfill; use current models for runtime fields and services/tests for transition and guard semantics.
- Keep `NULL`, empty string, unrecorded, unknown, not applicable, and pending analysis semantically distinct.
- Do not infer a production identity provider, person directory, role, scope, authorization rule, MES mapping, factory calendar, or deployment parameter.
- Do not mark Task 5, Task 7 overall, Task 8, Task 18 overall, or Task 19 overall complete.
- Preserve the existing uncommitted continuation-handoff checklist update and all other user changes.

## Review Focus

- `owner_name` must remain documented as free text rather than a real identity or responsibility-directory relation; Task 1 checks this wording explicitly.
- The three independent version fields must not be described as one shared work-order version; Task 1 checks all three names and scopes.
- Empty-string states must remain distinct from explicit unknown/pending values; Task 1 checks the complete stored-value sets.
- Migration `0003` and `0004` backfills must not be described as reversible; Task 1 checks for both forward backfills and noop reverse behavior.
- Delivering the baseline must not close composite Task 7 items that include unimplemented entities or audit behavior; Task 2 checks that Task 7 remains partial and prohibited completion language is absent.

---

### Task 1: Create the Current Model Data Dictionary

**Files:**
- Create: `docs/data-dictionary/2026-12-03-current-model-baseline.md`
- Reference: `apps/assets/models.py`
- Reference: `apps/workorders/models.py`
- Reference: `apps/assets/migrations/0001_initial.py`
- Reference: `apps/assets/migrations/0002_asset_import_batch.py`
- Reference: `apps/workorders/migrations/0001_initial.py`
- Reference: `apps/workorders/migrations/0002_workorder_state_version.py`
- Reference: `apps/workorders/migrations/0003_repairdetails.py`
- Reference: `apps/workorders/migrations/0004_workorderclassification.py`
- Reference: `apps/workorders/services/transitions.py`
- Reference: `apps/workorders/services/repairs.py`
- Reference: `apps/workorders/services/classifications.py`

**Interfaces:**
- Consumes: the exact current model/migration definitions and the approved design's fact-source precedence.
- Produces: `docs/data-dictionary/2026-12-03-current-model-baseline.md`, the single current-state reference consumed by Task 2 and later schema slices.

- [ ] **Step 1: Add baseline metadata and reading rules**

Create the document with its date, branch baseline, covered migrations, fact-source precedence, and explanations of Django `null`, `blank`, `default`, `on_delete`, and independent optimistic-version fields. State that it describes the current branch rather than a promised future schema.

- [ ] **Step 2: Document the asset and import entities**

Add relationship and field tables for `Asset`, `AssetImportBatch`, and `AssetImportIssue`. For every field record type, `NULL`/blank/default behavior, relationship/delete behavior, semantic meaning, constraint, and first migration. Explicitly describe `asset_code` display preservation, `asset_code_key` trimmed Unicode `casefold()` uniqueness, and `owner_name` as unapproved free text.

- [ ] **Step 3: Document the work-order entities**

Add the same field tables for `WorkOrder`, `RepairDetails`, `WorkOrderClassification`, and `WorkOrderStateEvent`. Record every relation to `Asset`, `settings.AUTH_USER_MODEL`, the duplicate primary work order, and the parent work order, including `PROTECT` versus `CASCADE` behavior.

- [ ] **Step 4: Document enums, empty values, and derived properties**

List every stored value and Chinese label for order types, work-order statuses, occurrence status, production impact, cause status, equipment status, report source, event classification, and exclusion reason. Explain `""` versus `NULL`, explicit `unknown`, `pending_analysis`, and non-applicable exclusion reason. Record `downtime_duration`, `needs_cause_follow_up`, `is_valid_failure`, `is_inspection_rectification`, and `is_excluded` as derived properties rather than columns.

- [ ] **Step 5: Document state events and named constraints**

Add the six legal event paths from creation through terminal states, the reason/actor rules, and service-layer version/guard notes. Add a constraint index using every current constraint name from the seven models and explain its effect without copying full ORM expressions.

- [ ] **Step 6: Document migration compatibility and unimplemented boundaries**

Describe `assets.0001`–`0002` and `workorders.0001`–`0004`, including the defaulted `state_version`, forward repair-detail backfill, database-alias-aware classification `get_or_create` backfill, and noop reverse functions. Finish with the exact unimplemented boundary from the design: real responsibility directory, risk rules, plans, MES, inspections, notifications, general change audit, cause-analysis follow-up, pages/APIs, and production permissions.

- [ ] **Step 7: Verify model and semantic coverage**

Run:

```bash
rg -n "^## |^### |AssetImportBatch|AssetImportIssue|RepairDetails|WorkOrderClassification|WorkOrderStateEvent|owner_name|asset_code_key|state_version|details_version|classification_version" docs/data-dictionary/2026-12-03-current-model-baseline.md
rg -n 'unrecorded|尚未记录|unknown|未知|pending_analysis|待分析|not_stopped|stopped|valid_failure|inspection_rectification|excluded' docs/data-dictionary/2026-12-03-current-model-baseline.md
rg -n "assets.0001|assets.0002|workorders.0001|workorders.0002|workorders.0003|workorders.0004|RunPython|noop|get_or_create|bulk_create" docs/data-dictionary/2026-12-03-current-model-baseline.md
```

Expected: the first command finds all seven entities plus the special identity/code/version fields; the second finds every distinct empty/unknown/pending/classification concept; the third finds all six migrations and both forward-only backfill mechanisms.

- [ ] **Step 8: Verify that no future schema is presented as current**

Run:

```bash
rg -n "未实现|不在当前基线|责任人目录|风险规则|维护计划|MES|点检|通知|通用.*审计|原因分析后续|生产权限" docs/data-dictionary/2026-12-03-current-model-baseline.md
```

Expected: every deferred capability appears only in the explicit unimplemented-boundary section or scope warnings, never in the current entity/field tables.

- [ ] **Step 9: Commit the standalone data dictionary**

```bash
git add docs/data-dictionary/2026-12-03-current-model-baseline.md
git commit -m "docs: add current model data dictionary"
```

### Task 2: Synchronize Backlog, Status, and Handoff

**Files:**
- Modify: `STATUS.md:7-34`
- Modify: `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md:15-40`
- Modify: `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md:197-207`
- Modify: `docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md:61-100`

**Interfaces:**
- Consumes: the dictionary path produced by Task 1.
- Produces: one consistent project state: current-model baseline delivered, Task 7 still partial, Task 5 still blocked, and no next implementation slice selected automatically.

- [ ] **Step 1: Record the baseline in the backlog**

Add a completed Task 7A delivery note linking `docs/data-dictionary/2026-12-03-current-model-baseline.md`. State that it covers only current asset/import/work-order fields, enums, events, constraints, and migrations. Leave the existing unchecked Task 7 items unchanged because they also require future models and complete audit behavior.

- [ ] **Step 2: Update project status**

Add the dictionary to the current baseline and keep Task 7 marked partial. Change the next-task text only enough to record that the former Task 7 documentation candidate has been delivered; keep Task 5 as the preferred blocked path and require explicit selection of any subsequent unblocked slice.

- [ ] **Step 3: Close the approved handoff candidate without closing Task 7**

Mark the two P1 checklist items for reviewing and bounding this Task 7 candidate complete. Link the delivered dictionary and state that further Task 7 model design is outside this slice and needs a new approval. Preserve all P0, P2, and P3 unchecked items.

- [ ] **Step 4: Verify status consistency and prohibited completion language**

Run:

```bash
rg -n "current-model-baseline|当前模型.*字典|Task 7A|Task 7.*部分完成|任务 7.*部分完成" STATUS.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md
rg -n "Task 7.*已完成|任务 7.*已完成|Task 5.*已完成|身份授权.*已实现" STATUS.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md
```

Expected: the first command finds the linked baseline and explicit partial status in all three documents; the second command returns no matches.

- [ ] **Step 5: Verify no schema drift and run repository gates**

Run:

```bash
env DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings
./scripts/codex-check
git diff --check
git status --short
```

Expected: `No changes detected`, `codex-check: PASS`, no diff errors, and only the intended dictionary/status/backlog/handoff/plan documents differ from the task-start baseline.

- [ ] **Step 6: Commit synchronized project guidance**

```bash
git add STATUS.md docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md
git commit -m "docs: record task 7 data dictionary baseline"
```

## Self-Review

- Spec coverage: Task 1 covers all seven current entities, relationships, fields, enums, empty-value semantics, derived properties, state events, constraints, six migrations, two backfills, and the complete unimplemented boundary; Task 2 covers all required status synchronization.
- Step scan: each step produces one bounded document section, one finite status update, one verification result, or one commit.
- Type/interface consistency: Task 2 consumes the exact dictionary path produced and committed by Task 1; all model and version names match the approved design.
- Review Focus: all five identified failure modes have explicit content or status checks in Task 1 or Task 2.
- Proportion: the plan remains documentation-only, uses two reviewable commits, and does not prescribe future model implementation.
