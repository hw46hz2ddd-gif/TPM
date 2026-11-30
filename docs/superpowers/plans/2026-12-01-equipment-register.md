# Equipment Register Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver the first usable equipment register with manual add/edit, XLSX import and anomaly reporting, search, equipment profiles, and stable QR links.

**Architecture:** Add a focused `apps.assets` Django app to the existing modular monolith. Keep equipment records and import audit batches in PostgreSQL; use Django forms/views/templates for the responsive workflow, openpyxl for validated read-only `.xlsx` input, and Segno for SVG QR responses.

**Tech Stack:** Python 3.12, Django 5.2, PostgreSQL 16, uv; optional local `openpyxl`, `segno`, and `defusedxml` dependencies.

**Spec:** `docs/superpowers/specs/2026-12-01-equipment-register-design.md`

## Global Constraints

- `openpyxl>=3.1.5,<3.2`, `segno>=1.6.6,<2`, and `defusedxml>=0.7.1,<0.8` belong only to the `equipment-register` optional dependency group; production approval and package sourcing remain with IT.
- XLSX import reads only the first worksheet in read-only mode; formula cells and macro workbooks are rejected.
- The importer uses `defusedxml`; it does not execute formulas or persist the uploaded workbook.
- Do not hard-code an upload-size limit; IT must confirm and configure that value before production.
- Asset codes are trimmed, compared case-insensitively using Unicode `casefold()`, and displayed with their entered casing.
- Required asset fields are asset code, name, model, location, commissioning year, and owner name; missing values are never defaulted.
- A workbook with any issue writes zero assets, records a failed batch and row/file issues, and offers a CSV report; a valid workbook inserts all rows in one transaction and never overwrites existing assets.
- QR payloads contain only the full equipment-profile URL; the QR route returns SVG and uses the stable asset UUID.
- Production QR URLs use the canonical `ASSET_PUBLIC_ORIGIN`; debug mode may use the request origin. Production proxy/TLS must be configured around the same canonical origin.
- Do not implement authentication, role permissions, a full edit audit trail, or the broader factory deployment configuration in this slice; production use remains blocked on the related project tasks. The canonical QR-origin setting is required to prevent request headers changing printed destinations.

## Review Focus

- Asset codes differing only by surrounding whitespace, Unicode case-folding, or concurrent database insertion must never create duplicates — Task 1 and Task 3 test model uniqueness, normalized duplicates, and a database conflict rollback.
- Formula cells, macro-enabled files, malformed ZIP/XLSX files, and XML entity expansion must fail safely without partial asset writes — Task 3 tests each rejected input and verifies the batch issue and zero inserted assets.
- Unknown, repeated, or missing headers and mixed valid/invalid rows must produce actionable row/header issues while preserving all-or-nothing import behavior — Task 3 tests header mapping and mixed-row rollback.
- Imported values containing HTML or CSV formula prefixes must not execute in rendered pages or when opening the anomaly report in spreadsheet software — Task 2 and Task 3 test escaped HTML and neutralized CSV cells.
- Incoming Host headers and ports must not alter the production QR destination or SVG content — tests use a configured canonical origin, stable UUID destination, and absence of business fields from SVG.

---

### Task 1: Equipment Domain and Database Constraints

**Files:**
- Create: `apps/assets/__init__.py`
- Create: `apps/assets/apps.py`
- Create: `apps/assets/models.py`
- Create: `apps/assets/migrations/0001_initial.py`
- Create: `apps/assets/tests/__init__.py`
- Create: `apps/assets/tests/test_models.py`
- Create: `config/test_settings.py`
- Modify: `pyproject.toml`
- Modify: `uv.lock`
- Modify: `config/settings.py`

**Interfaces:**
- Produces `apps.assets.models.Asset` with UUID primary key `id`, `asset_code` (`CharField`, max 255), `asset_code_key` (`TextField`, unique), required 255-character `name`, `model`, `location`, and `owner_name`, positive integer `commissioning_year`, optional 255-character `production_line`, `process`, and `manufacturer`, and `created_at`/`updated_at` timestamps.
- Produces `normalize_asset_code(value: str) -> str`, which strips surrounding whitespace then applies Unicode `casefold()`.
- The test settings module uses an in-memory SQLite database so Django database tests run without a developer PostgreSQL service; project runtime settings continue to use PostgreSQL.
- The test settings module allows `testserver` and `example.test` for client and QR URL tests.
- The `equipment-register` optional dependency group contains the three exact ranges in Global Constraints.

- [x] **Step 1: Write failing model tests**
  - `test_asset_has_stable_uuid_and_timestamps`: create an asset; assert its primary key is a UUID and both timestamps exist; update the display code and assert the same UUID remains.
  - `test_asset_code_is_trimmed_and_normalized`: save `" Pump-A  "`; assert display is `"Pump-A"` and key is `"pump-a"`.
  - `test_casefolded_asset_code_is_unique`: save `"Straße-1"`; assert saving `"STRASSE-1"` raises `IntegrityError`.
  - `test_optional_asset_fields_default_blank`: assert optional fields can be blank without weakening required field declarations.

- [x] **Step 2: Run the focused tests and confirm they fail**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.assets.tests.test_models --verbosity 2`

Expected: FAIL because the app/model/test settings do not exist.

- [x] **Step 3: Implement the app, model, optional dependencies, and test settings**
  - Register `apps.assets.apps.AssetsConfig` in `INSTALLED_APPS`.
  - Add the model fields and database unique constraint for `asset_code_key`; normalize the display and key on every model save.
  - Add the optional dependency group without moving any new dependency into the base install.
  - Generate the initial migration with Django and make `config.test_settings` override only the database engine/name to in-memory SQLite.

- [x] **Step 4: Run model tests and project checks**

Run: `uv sync --extra equipment-register`

Expected: PASS; the optional import/QR/XML dependencies are installed and locked.

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.assets.tests.test_models --verbosity 2`

Expected: PASS; all model tests pass and the UUID remains stable after edits.

- [x] **Step 5: Commit Task 1**

```bash
git add apps/assets config pyproject.toml uv.lock
git commit -m "feat: add equipment asset model"
```

### Task 2: Register Pages, Manual Editing, Search, and QR

**Files:**
- Create: `apps/assets/forms.py`
- Create: `apps/assets/urls.py`
- Create: `apps/assets/views.py`
- Create: `apps/assets/tests/test_views.py`
- Create: `apps/assets/templates/assets/asset_list.html`
- Create: `apps/assets/templates/assets/asset_detail.html`
- Create: `apps/assets/templates/assets/asset_form.html`
- Modify: `config/urls.py`

**Interfaces:**
- Produces named routes `assets:list` (`/assets/`), `assets:create`, `assets:detail` (`/assets/<uuid>/`), `assets:update`, and `assets:qr` (`/assets/<uuid>/qr.svg`).
- `AssetForm` is shared by create and update views and uses the model normalization/uniqueness rule.
- List search matches `asset_code`, `name`, or `location` with case-insensitive containment; an empty query returns the full register.
- The QR view creates the absolute `assets:detail` URL from the current trusted request and returns SVG only.

- [x] **Step 1: Write failing page and form tests**
  - `test_create_asset_requires_all_required_fields`: submit each missing required field and assert the form is invalid with a field error.
  - `test_create_and_edit_asset_preserve_uuid`: create through the form, edit its code, and assert both saves retain the same UUID.
  - `test_duplicate_code_is_case_insensitive`: reject a code colliding after strip and casefold, including the existing record itself being excluded during edit.
  - `test_asset_search_matches_code_name_and_location`: assert a query matches each of the three fields and excludes unrelated records.
  - `test_detail_and_qr_routes_use_same_asset`: assert profile and QR routes resolve the same UUID and SVG includes only the trusted full profile URL, not name/model/code.
  - `test_asset_values_are_html_escaped`: render a name containing markup and assert it is displayed as text.

- [x] **Step 2: Run focused tests and confirm they fail**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.assets.tests.test_views --verbosity 2`

Expected: FAIL because routes, forms, views, and templates do not exist.

- [x] **Step 3: Implement shared form validation and register views**
  - Implement list/search, detail, create, update, and QR views using the route names in the Interfaces block.
  - Generate QR with Segno SVG output; use `ASSET_PUBLIC_ORIGIN` in production and the request origin in local debug mode.
  - Add responsive templates with list columns, no-result state, create/edit errors, profile fields, and links to edit/QR.

- [x] **Step 4: Run focused page tests**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.assets.tests.test_views --verbosity 2`

Expected: PASS; create/edit, search, profile, QR, and output escaping tests pass.

- [x] **Step 5: Commit Task 2**

```bash
git add apps/assets config/urls.py
git commit -m "feat: add equipment register pages and qr"
```

### Task 3: XLSX Template, Atomic Import, and Anomaly CSV

**Files:**
- Create: `apps/assets/services/__init__.py`
- Create: `apps/assets/services/imports.py`
- Create: `apps/assets/tests/test_imports.py`
- Create: `apps/assets/templates/assets/asset_import.html`
- Create: `apps/assets/templates/assets/asset_import_batch.html`
- Modify: `apps/assets/templates/assets/asset_list.html`
- Modify: `apps/assets/models.py`
- Create: `apps/assets/migrations/0002_asset_import_batch.py`
- Modify: `apps/assets/urls.py`
- Modify: `apps/assets/views.py`

**Interfaces:**
- Produces `AssetImportBatch` with UUID, original filename, success/failed status, imported/issue counts, and creation time.
- Produces `AssetImportIssue` with batch, optional XLSX row number, field/header, original value, and a user-readable reason.
- `import_asset_workbook(uploaded_file, *, filename: str) -> AssetImportBatch` validates the complete first sheet, records failed batches/issues, and writes valid assets in a single transaction only when there are no issues.
- `build_asset_template() -> bytes` returns an `.xlsx` with the nine Chinese headers; the importer also accepts the nine English aliases from the spec. `build_import_report(batch: AssetImportBatch) -> bytes` returns UTF-8-with-BOM CSV.
- Produces routes `assets:import`, `assets:template`, `assets:import_batch`, and `assets:import_report`.

- [x] **Step 1: Write failing import tests**
  - `test_valid_workbook_imports_every_row_and_records_success_batch`: construct an in-memory workbook with Chinese headers; assert both assets and a success batch are written.
  - `test_template_contains_chinese_headers_and_import_accepts_aliases`: assert the template has all nine Chinese columns and a workbook with the nine English aliases imports successfully.
  - `test_missing_required_values_invalid_year_and_duplicates_write_zero_assets`: mix valid and invalid rows; assert zero new assets and row/field-specific issues.
  - `test_database_duplicate_and_casefolded_file_duplicate_are_reported`: assert existing code and repeated normalized codes block the complete batch.
  - `test_unknown_missing_repeated_headers_and_empty_sheet_fail`: assert file/header issues are persisted and no assets are created.
  - `test_unsupported_extension_formula_macro_corrupt_and_xml_entity_inputs_are_rejected`: assert each input records a failed batch without inserting assets; assert openpyxl sees `defusedxml` enabled.
  - `test_successful_batch_is_atomic_when_unique_conflict_occurs`: force an `IntegrityError` during insert and assert rollback plus a failed batch issue.
  - `test_report_csv_neutralizes_spreadsheet_formula_prefixes`: assert values beginning with `=`, `+`, `-`, or `@` are neutralized in the downloadable CSV while the stored issue retains its original value.
  - `test_upload_summary_and_csv_download_routes`: assert a user can download the template, submit a workbook, see batch counts, and download the issue report.

- [x] **Step 2: Run focused import tests and confirm they fail**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.assets.tests.test_imports --verbosity 2`

Expected: FAIL because import models, service, and routes do not exist.

- [x] **Step 3: Add import models and migration**
  - Add batch and issue models without storing uploaded file contents.
  - Keep batch creation outside the asset insertion transaction so failed attempts remain auditable.

- [x] **Step 4: Implement workbook parsing and all-or-nothing persistence**
  - Use the optional extra declared in Task 1; load `.xlsx` with `read_only=True` and `data_only=False`; reject macro archives, formulas, invalid ZIP/XML, unknown/missing/repeated headers, and rows with invalid required values.
  - Accept the documented Chinese headers and English aliases; ignore fully blank rows; report Excel row numbers and normalized field names. Accept only positive whole-number commissioning years, not fractional years.
  - Check duplicates in the workbook and current database before writing; insert all candidates atomically and convert a uniqueness race into a failed batch issue after rollback.
  - Do not add a guessed file-size limit; keep the upload-size production decision in the IT blocker list.

- [x] **Step 5: Implement template/report endpoints and upload screens**
  - Generate the standard template in memory, render the import instructions/summary, add an import link to the asset list, and stream the CSV report with unsafe spreadsheet-leading cell values neutralized.
  - Escape all displayed user-controlled file names and issue values through Django templates.

- [x] **Step 6: Run focused import tests**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings apps.assets.tests.test_imports --verbosity 2`

Expected: PASS; valid batches insert all rows; every invalid batch inserts zero assets and exposes actionable issues.

- [x] **Step 7: Commit Task 3**

```bash
git add apps/assets pyproject.toml uv.lock
git commit -m "feat: add xlsx equipment import reports"
```

### Task 4: Reconcile Project Status and Verify the Complete Slice

**Files:**
- Modify: `STATUS.md`
- Modify: `CONTEXT.md`
- Modify: `README.md`
- Modify: `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`
- Modify: `docs/superpowers/specs/2026-12-01-equipment-register-design.md`
- Modify: `docs/superpowers/plans/2026-12-01-equipment-register.md`

**Interfaces:**
- `STATUS.md` records this slice as implemented, names the next backlog task, and lists IT production blockers.
- `README.md` documents local setup, enabling `--extra equipment-register`, migration, run commands, and register/import URLs.
- The backlog marks only requirements fully delivered by this slice complete; it leaves authentication, audit, deployment, and unrelated workflows open.

- [x] **Step 1: Run the complete Django suite and structural check**

Run: `DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 2`

Expected: PASS; the complete suite includes the existing health tests and all asset tests.

Run: `./scripts/codex-check`

Expected: PASS.

- [x] **Step 2: Run Django configuration and migration checks**

Run: `DEBUG=true uv run python manage.py check`

Expected: PASS with no system-check issues.

Run: `DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings`

Expected: PASS with no uncommitted model changes.

- [x] **Step 3: Reconcile documentation and production blockers**
  - Record that import/QR extras are local optional dependencies and production sourcing requires IT approval.
  - Keep upload-size configuration, proxy/TLS host, authentication, role permissions, and full audit as open production dependencies.
  - Update the backlog only for implemented FR-01/FR-02 register behavior; preserve remaining project tasks.

- [x] **Step 4: Commit Task 4**

```bash
git add STATUS.md CONTEXT.md README.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md docs/superpowers/specs/2026-12-01-equipment-register-design.md docs/superpowers/plans/2026-12-01-equipment-register.md
git commit -m "docs: record equipment register delivery"
```
