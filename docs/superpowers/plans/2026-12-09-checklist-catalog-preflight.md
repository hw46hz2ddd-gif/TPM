# Task 12 Checklist Catalog Preflight Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a safe, read-only preflight that extracts static checklist catalog items from the four approved workbook sheets and reports ambiguous or malformed catalog data without writing database rows.

**Architecture:** Extract the existing XLSX archive/opening safeguards into a small domain-neutral module and keep the asset importer behind its existing `InvalidWorkbook` contract. Build `apps.maintenance.checklist_catalog` as a pure, immutable parser that consumes the shared reader, accumulates structural issues, and separates diagnostic candidates from uniquely consumable items.

**Tech Stack:** Python 3.12, Django 5.2 test runner, `openpyxl` 3.1.x, `defusedxml` 0.7.x, `dataclasses`, `enum.StrEnum`, `unittest`

**Spec:** `docs/superpowers/specs/2026-12-09-checklist-catalog-preflight-design.md`

## Global Constraints

- Start from `origin/main@c37d70e`; do not include PR #9 risk-scoring commits.
- Accept only `.xlsx`; reject VBA parts, macro-enabled content types, unsafe XML parsing, corrupt archives, and unreadable workbooks.
- Open with `read_only=True` and `data_only=False`; never execute or trust formulas.
- Require exactly the named sheets `Checklist - Daily`, `Checklist - Weekly`, `Checklist - Monthly`, and `Checklist - Other`.
- Search only the first 25 rows of each sheet for the exact trimmed headers `Task ID`, `Task Description\nCN`, and `Responsible`.
- Only `Operator` and `Maintenance` are valid responsibility values, matched case-insensitively after trimming.
- A template row may be skipped only when it immediately follows the header and all three required cells are formulas.
- Do not add models, migrations, pages, APIs, persistence, device applicability, schedules, plans, work orders, MES reads, or production dependencies.
- Keep `openpyxl`, `segno`, and `defusedxml` in the existing `equipment-register` optional dependency group; production sourcing remains subject to IT approval.
- Use TDD for product behavior and keep each task as a separate commit.

## Review Focus

- A seekable file object positioned away from byte zero must still parse because the shared reader rewinds before ZIP inspection and before `openpyxl` loading; Task 1 pins this.
- A malformed or entity-bearing `[Content_Types].xml` must become a stable `WorkbookReadError`, never an uncaught parser exception; Task 1 pins this.
- A partial header row, a repeated required header, or a complete header beyond row 25 must produce deterministic table issues rather than guessing; Task 3 pins this.
- Literal text with a leading apostrophe before `=` must remain text, while actual formula cells outside the one template position must be rejected; Task 3 pins this.
- Task IDs differing only by surrounding whitespace or Unicode case must conflict across sheets and remain visible in `candidates` but not `items`; Task 3 pins this.

---

### Task 1: Extract the shared safe XLSX reader

**Files:**
- Create: `apps/common/__init__.py`
- Create: `apps/common/workbooks.py`
- Create: `apps/common/tests/__init__.py`
- Create: `apps/common/tests/test_workbooks.py`
- Modify: `apps/assets/services/imports.py:1-214`
- Test: `apps/assets/tests/test_imports.py`
- Test: `apps/assets/tests/test_source_preflight.py`

**Interfaces:**
- Produces: `WorkbookReadError(reason: str, *, original_value: str = "")`
- Produces: `open_xlsx_workbook(uploaded_file: BinaryIO, *, filename: str)` returning an open read-only `openpyxl` workbook that the caller must close
- Preserves: `apps.assets.services.imports.InvalidWorkbook` and all current asset-import error messages

- [ ] **Step 1: Write the failing shared-reader tests**

Add `SafeWorkbookReaderTests` covering:

```python
def test_opens_xlsx_from_nonzero_stream_position(self):
    stream = io.BytesIO(workbook_bytes())
    stream.seek(len(stream.getvalue()))
    workbook = open_xlsx_workbook(stream, filename="catalog.xlsx")
    self.assertTrue(workbook.read_only)
    self.assertEqual(workbook.sheetnames, ["Sheet"])
    workbook.close()

def test_rejects_non_xlsx_macro_corrupt_and_unsafe_content_types(self):
    # Each case raises WorkbookReadError with the stable reason category.
```

Include plain bytes, `.xlsm`, a VBA marker, corrupt ZIP content, and an entity-bearing `[Content_Types].xml`. Assert `reason` and `original_value`, not implementation exception types.

- [ ] **Step 2: Run the shared-reader test to verify RED**

Run: `DEBUG=true uv run python manage.py test apps.common.tests.test_workbooks --settings=config.test_settings --verbosity 2`

Expected: FAIL because `apps.common.workbooks` does not exist.

- [ ] **Step 3: Implement the shared reader**

In `apps/common/workbooks.py`, implement the exact public interface above. Move the archive, macro-content, `DEFUSEDXML`, rewind, and `load_workbook(..., read_only=True, data_only=False)` behavior from `_read_workbook`; keep stable Chinese reason categories on `WorkbookReadError.reason`.

- [ ] **Step 4: Adapt the asset importer without changing its public behavior**

Replace `_read_workbook` internals in `apps/assets/services/imports.py` with a thin call to `open_xlsx_workbook`. Catch `WorkbookReadError` and raise `InvalidWorkbook(exc.reason, original_value=exc.original_value)` with exception chaining. Remove imports that became unused; do not change callers of `_read_workbook`.

- [ ] **Step 5: Run focused reader and asset tests**

Run: `DEBUG=true uv run python manage.py test apps.common.tests.test_workbooks apps.assets.tests.test_imports apps.assets.tests.test_source_preflight apps.assets.tests.test_source_remediation --settings=config.test_settings --verbosity 1`

Expected: PASS; existing asset imports, Task 9 preflight, macro rejection, formula rejection, and remediation behavior remain unchanged.

- [ ] **Step 6: Commit**

```bash
git add apps/common apps/assets/services/imports.py
git commit -m "refactor: share safe xlsx workbook reader"
```

### Task 2: Parse a valid checklist catalog

**Files:**
- Create: `apps/maintenance/__init__.py`
- Create: `apps/maintenance/checklist_catalog.py`
- Create: `apps/maintenance/tests/__init__.py`
- Create: `apps/maintenance/tests/test_checklist_catalog.py`

**Interfaces:**
- Consumes: `open_xlsx_workbook(uploaded_file: BinaryIO, *, filename: str)` from Task 1
- Produces: `ChecklistCadence(StrEnum)` values `daily`, `weekly`, `monthly`, `other`
- Produces: `ChecklistResponsible(StrEnum)` values `operator`, `maintenance`
- Produces: frozen `ChecklistCatalogItem(sheet_name, source_row_number, cadence, task_id, description_cn, responsible)`
- Produces: frozen `ChecklistCatalogIssue(sheet_name, row_number, field_name, original_value, reason)`
- Produces: frozen `ChecklistCatalogPreflight(candidates, items, issues, discovered_sheet_names, missing_sheet_names)` with derived counts and `is_valid`
- Produces: `preflight_checklist_catalog(uploaded_file: BinaryIO, *, filename: str) -> ChecklistCatalogPreflight`

- [ ] **Step 1: Write the failing valid-catalog test and workbook builder**

Create a synthetic workbook helper that creates all four named sheets, places the exact headers on rows 3, 7, 10, and 25, inserts an all-formula template row immediately after each header, then adds one static Operator or Maintenance row.

Assert:

```python
result = preflight_checklist_catalog(io.BytesIO(content), filename="catalog.xlsx")
self.assertTrue(result.is_valid)
self.assertEqual(len(result.candidates), 4)
self.assertEqual(result.candidates, result.items)
self.assertEqual([item.cadence for item in result.items], [
    ChecklistCadence.DAILY,
    ChecklistCadence.WEEKLY,
    ChecklistCadence.MONTHLY,
    ChecklistCadence.OTHER,
])
self.assertEqual(result.operator_count, 2)
self.assertEqual(result.maintenance_count, 2)
self.assertEqual(result.issues, ())
```

Also assert trimmed Task IDs/descriptions, one-based source row numbers, fixed sheet order, and that the template formulas are never returned.

- [ ] **Step 2: Run the valid-catalog test to verify RED**

Run: `DEBUG=true uv run python manage.py test apps.maintenance.tests.test_checklist_catalog.ChecklistCatalogPreflightTests.test_parses_valid_catalog_and_skips_adjacent_formula_templates --settings=config.test_settings --verbosity 2`

Expected: FAIL because `apps.maintenance.checklist_catalog` does not exist.

- [ ] **Step 3: Implement immutable types and happy-path parsing**

In `apps/maintenance/checklist_catalog.py`, define:

```python
HEADER_SCAN_LIMIT = 25
REQUIRED_HEADERS = ("Task ID", "Task Description\nCN", "Responsible")
SHEET_CADENCES = (
    ("Checklist - Daily", ChecklistCadence.DAILY),
    ("Checklist - Weekly", ChecklistCadence.WEEKLY),
    ("Checklist - Monthly", ChecklistCadence.MONTHLY),
    ("Checklist - Other", ChecklistCadence.OTHER),
)
```

Locate one exact trimmed header row per sheet within rows 1-25, skip only the immediately adjacent all-formula row, parse static strings, normalize responsibility values, close the workbook in `finally`, and return results in `SHEET_CADENCES` then source-row order.

- [ ] **Step 4: Add derived result properties**

Implement `candidate_count`, `item_count`, `cadence_counts`, `operator_count`, `maintenance_count`, and `is_valid`. Counts use `items`; `is_valid` is true only when `issues` and `missing_sheet_names` are both empty.

- [ ] **Step 5: Run the focused test**

Run: `DEBUG=true uv run python manage.py test apps.maintenance.tests.test_checklist_catalog --settings=config.test_settings --verbosity 1`

Expected: PASS for the valid catalog case.

- [ ] **Step 6: Commit**

```bash
git add apps/maintenance
git commit -m "feat: parse checklist catalog workbooks"
```

### Task 3: Accumulate structural issues and resolve duplicate semantics

**Files:**
- Modify: `apps/maintenance/checklist_catalog.py`
- Modify: `apps/maintenance/tests/test_checklist_catalog.py`

**Interfaces:**
- Extends: `preflight_checklist_catalog(...)` to return partial diagnostics for business-structure errors
- Preserves: shared `WorkbookReadError` propagation for file-safety failures
- Guarantees: duplicate candidates remain in `candidates` but are absent from `items`

- [ ] **Step 1: Write failing sheet/header issue tests**

Add table-driven cases for:

- one missing named sheet while the other three still parse;
- complete headers on row 26 only;
- a partial header row;
- a repeated `Task ID` header;
- an existing sheet with no static candidates after the template row.

Assert stable `sheet_name`, `row_number`, `field_name`, and reason categories; assert other valid sheets still contribute candidates and every case has `is_valid is False`.

- [ ] **Step 2: Run the header issue tests to verify RED**

Run: `DEBUG=true uv run python manage.py test apps.maintenance.tests.test_checklist_catalog.ChecklistCatalogPreflightTests.test_reports_missing_sheets_and_invalid_catalog_headers --settings=config.test_settings --verbosity 2`

Expected: FAIL because issue accumulation is incomplete.

- [ ] **Step 3: Implement deterministic sheet and header issues**

Record missing-sheet issues without fuzzy matching. Detect partial/repeated headers inside the 25-row window and distinguish them from “未找到目录表头”. If no static candidate remains for a present sheet, add a table-level `catalog` issue. Continue parsing independent sheets.

- [ ] **Step 4: Write failing row-validation and formula tests**

Cover empty, boolean, and numeric Task ID/description/responsibility values; unknown responsibility; a formula row outside the adjacent template position; a mixed static/formula adjacent row; and literal text `'=SUM(A1:A2)` accepted as static text. Assert one issue per invalid field and no item for an invalid row.

- [ ] **Step 5: Run the row tests to verify RED**

Run: `DEBUG=true uv run python manage.py test apps.maintenance.tests.test_checklist_catalog.ChecklistCatalogPreflightTests.test_reports_invalid_static_rows_and_non_template_formulas --settings=config.test_settings --verbosity 2`

Expected: FAIL because row validation is incomplete.

- [ ] **Step 6: Implement static-field and formula validation**

Accept only nonblank `str` values for the three business fields. Treat explicit formulas and cells covered by a formula range as formula-backed, including range members that carry cached text. Skip the adjacent row only when all three business cells are formulas; every other formula occurrence produces a field issue. Match responsibility after `strip().casefold()` and emit the two enums.

- [ ] **Step 7: Write failing duplicate and no-write tests**

Create same-sheet and cross-sheet Task IDs that differ only by surrounding whitespace/case. Assert every structurally valid row stays in `candidates`, all rows in each conflict group are absent from `items`, each source gets a duplicate issue, and valid nonconflicting rows remain in `items`.

Run the call in a Django `TestCase` and assert `Asset`, `AssetImportBatch`, and `AssetImportIssue` counts are `(0, 0, 0)` before and after.

- [ ] **Step 8: Run the duplicate test to verify RED**

Run: `DEBUG=true uv run python manage.py test apps.maintenance.tests.test_checklist_catalog.ChecklistCatalogPreflightTests.test_keeps_duplicate_candidates_out_of_consumable_items_without_database_writes --settings=config.test_settings --verbosity 2`

Expected: FAIL because duplicate filtering is incomplete.

- [ ] **Step 9: Implement duplicate grouping and stable ordering**

Use `task_id.strip().casefold()` across all candidates. Add one issue per conflicting source, exclude the entire group from `items`, and sort issues by approved sheet order, row number with table/file issues first, then required field order. Do not merge or choose a canonical row.

- [ ] **Step 10: Run maintenance and asset regression suites**

Run: `DEBUG=true uv run python manage.py test apps.maintenance apps.common apps.assets --settings=config.test_settings --verbosity 1`

Expected: PASS; parser issues are deterministic and all existing asset behavior remains green.

- [ ] **Step 11: Commit**

```bash
git add apps/maintenance/checklist_catalog.py apps/maintenance/tests/test_checklist_catalog.py
git commit -m "feat: validate checklist catalog preflight"
```

### Task 4: Verify the real workbook and record the bounded delivery

**Files:**
- Modify: `CONTEXT.md`
- Modify: `STATUS.md`
- Modify: `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`
- Create: `docs/handoffs/2026-12-09-task-12-checklist-catalog-preflight-handoff.md`

**Interfaces:**
- Consumes: `preflight_checklist_catalog(...)` from Tasks 2-3
- Records: real-file facts only; no source workbook, generated workbook, or database content is modified

- [ ] **Step 1: Run the real-file read-only check**

Use the supplied `TE_TPM_Database.xlsx` path from the Task 9 handoff and invoke `preflight_checklist_catalog` inside a Django shell with `config.test_settings`. In that same process, first run migrations against the in-memory SQLite test database, then capture before/after counts for `Asset`, `AssetImportBatch`, and `AssetImportIssue`. Do not point the check at a development or production database.

The original design-time estimate counted 169 displayed rows. The read-only review established that all three fields in those rows belong to array-formula ranges. The observed result follows.

```text
is_valid=False
candidate_count=0
item_count=0
cadence_counts={daily: 0, weekly: 0, monthly: 0, other: 0}
responsible_counts={operator: 0, maintenance: 0}
issues=511 (507 formula-backed fields and 4 sheets without static candidates)
database_counts_before=(0, 0, 0)
database_counts_after=(0, 0, 0)
```

If these facts differ, stop and report the observed read-only result; do not alter the source file or loosen validation to force the expected counts.

- [ ] **Step 2: Update durable project context and status**

Record the implemented `apps.maintenance.checklist_catalog` boundary, shared safe reader, formula-template rule, real-file counts, and zero-write evidence. State explicitly that Task 12 remains partial and that device applicability, specific `Other` cadence, persistence, plans, work orders, pages/APIs, permissions, reminders, calendar data, and MES remain open.

- [ ] **Step 3: Update the backlog and write the handoff**

Mark only the bounded read-only catalog-preflight sub-outcome as complete; do not check off Task 12 end-to-end acceptance items. The handoff must include branch/base/head, changed interfaces, exact verification, real-file facts, blockers, and the next approved decision point.

- [ ] **Step 4: Run complete verification**

Run each command separately and retain exact output:

```bash
DEBUG=true uv run python manage.py test apps.maintenance.tests.test_checklist_catalog --settings=config.test_settings --verbosity 2
DEBUG=true uv run python manage.py test apps.assets --settings=config.test_settings --verbosity 1
DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 1
DEBUG=true uv run python manage.py check --settings=config.test_settings
DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings
git diff --check
./scripts/codex-check
```

Expected: all tests pass; system check reports no issues; no migration changes; both repository checks pass.

- [ ] **Step 5: Commit**

```bash
git add CONTEXT.md STATUS.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md docs/handoffs/2026-12-09-task-12-checklist-catalog-preflight-handoff.md
git commit -m "docs: record checklist catalog preflight delivery"
```

- [ ] **Step 6: Request whole-branch review**

Review the branch against `origin/main@c37d70e` for scope, security regression in the shared reader, parser semantics, no-write guarantees, documentation accuracy, and test coverage. Resolve findings before offering integration options.
