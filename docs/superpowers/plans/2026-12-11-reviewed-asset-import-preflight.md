# Reviewed Asset Import Preflight Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Validate an approved asset-remediation workbook against its pristine source evidence and produce an auditable, normalized import-preview workbook without accessing or changing database rows.

**Architecture:** A new pure service opens the pristine/reviewed workbook pair through the shared safe XLSX reader, compares immutable evidence, validates approvals, and returns frozen records plus blocking issues and accepted exceptions. A separate renderer produces a four-sheet preview/report, and a management command installs it atomically using a shared exclusive-output helper. The current importer and database models remain unchanged.

**Tech Stack:** Python 3.12, Django 5.2 LTS, `openpyxl`, `defusedxml`, Django `TestCase`, `uv`

**Spec:** `docs/superpowers/specs/2026-12-11-reviewed-asset-import-preflight-design.md`

## Global Constraints

- Accept `.xlsx` only and open both inputs through `apps.common.workbooks.open_xlsx_workbook` with formulas unevaluated.
- Require exactly `说明与摘要`, `资产确认`, and `重复冲突明细` in that order.
- Compare `资产确认!A:P` and the complete `重复冲突明细` sheet cell-for-cell, including row order and value type, against the pristine remediation workbook.
- Never import Django models from the preflight service or renderer and never create/update `Asset`, `AssetImportBatch`, `AssetImportIssue`, or any other database row.
- Keep the current `Asset` model, migrations, importer behavior, web routes, permissions, and production dependencies unchanged.
- Keep criticality, serial number, description, model mark, parent hierarchy, exact approval values, review notes, and provenance even when the current `Asset` model cannot store them.
- A blocked result must render a header-only `导入预览`, install the report atomically, and make the command return non-zero.
- Refuse to overwrite an existing output and remove only the temporary file owned by the failing invocation.
- Real inputs and generated previews stay under `/artifacts/generated/` or another explicit local ignored path and are never committed.

## Review Focus

- A source-evidence cell with the same displayed text but a changed stored type must block; `test_source_evidence_compares_value_types_not_only_display_text` pins this in Task 1.
- Understated worksheet dimensions must not hide appended evidence or approvals; `test_understated_dimensions_do_not_hide_extra_rows` pins bounded `reset_dimensions()` traversal in Task 1.
- A reviewed workbook paired with the wrong pristine workbook must block without guessing a baseline; `test_mismatched_pristine_reviewed_pair_is_blocked` pins this in Task 1.
- A blank serial exception requires a nonblank static review note; whitespace or a formula note must block; `test_blank_serial_requires_static_review_note` pins this in Task 2.
- A blocked command must retain the report but expose no preview rows and return non-zero; `test_blocked_command_installs_report_then_returns_nonzero` pins this in Task 4.

---

## File Structure

- Create `apps/assets/services/reviewed_asset_preflight.py`: frozen result types, paired-workbook provenance comparison, approval validation, parent graph checks, and current-model projection.
- Create `apps/assets/tests/test_reviewed_asset_preflight.py`: paired-workbook fixtures and service behavior.
- Create `apps/assets/services/reviewed_asset_preview.py`: four-sheet XLSX renderer only.
- Create `apps/assets/tests/test_reviewed_asset_preview.py`: successful/blocked workbook content and safety checks.
- Create `apps/assets/management/workbook_outputs.py`: shared atomic exclusive-output helper moved from the existing remediation command.
- Modify `apps/assets/management/commands/build_asset_remediation_workbook.py`: import the shared output helper without behavior changes.
- Create `apps/assets/management/commands/build_reviewed_asset_import_preview.py`: filesystem entry point for the paired preflight and renderer.
- Create `apps/assets/tests/test_reviewed_asset_preview_command.py`: command, blocked-report, overwrite, race, and cleanup tests.
- Modify `apps/assets/tests/test_remediation_command.py`: point writer-level patches/tests at the shared helper while preserving existing command behavior.
- Modify `apps/assets/services/imports.py`: expose the existing commissioning-year parser as `parse_commissioning_year` for the preflight service and current importer.
- Modify `apps/assets/tests/test_imports.py`: pin the renamed parser through existing import behavior.
- Modify `STATUS.md` and create `docs/handoffs/2026-12-11-reviewed-asset-import-preflight-handoff.md`: record delivery, real-workbook evidence, and the continuing no-import gate.

### Task 1: Establish paired-workbook provenance and immutable result types

**Files:**
- Create: `apps/assets/services/reviewed_asset_preflight.py`
- Create: `apps/assets/tests/test_reviewed_asset_preflight.py`

**Interfaces:**
- Consumes: `open_xlsx_workbook(uploaded_file: BinaryIO, *, filename: str)`; `CONFIRMATION_HEADERS`, `DUPLICATE_HEADERS`, `SUMMARY_SHEET`, `CONFIRMATION_SHEET`, and `DUPLICATE_SHEET` from `apps.assets.services.source_remediation`.
- Produces: `ReviewedAssetIssue`, `ReviewedAssetException`, `ReviewedAssetApproval`, and `ReviewedAssetPreflight` frozen dataclasses.
- Produces: `preflight_reviewed_asset_workbook(pristine_file: BinaryIO, reviewed_file: BinaryIO, *, pristine_filename: str, reviewed_filename: str) -> ReviewedAssetPreflight`.
- `ReviewedAssetPreflight` fields: `pristine_sha256: str`, `reviewed_sha256: str`, `approvals: tuple[ReviewedAssetApproval, ...]`, `issues: tuple[ReviewedAssetIssue, ...]`, `accepted_exceptions: tuple[ReviewedAssetException, ...]`, `source_row_count: int`, `duplicate_group_count: int`, `criticality_counts: tuple[tuple[str, int], ...]`, `blank_parent_count: int`, and `blank_serial_count: int`; property `ready_for_import_preview` is `not issues`.
- `ReviewedAssetIssue`/`ReviewedAssetException` fields: `row_number: int | None`, `asset_id: str`, `field_name: str`, `original_value: str`, and `reason: str`.
- Preserves: no ORM imports or queries; catch `WorkbookReadError` from the shared reader and raise `InvalidWorkbook` with the same reason/original value, matching the existing asset-workbook services.

- [ ] **Step 1: Write the failing matching-pair contract test**

Create a pristine remediation workbook with `build_source_asset_remediation_workbook`, save a separately edited copy, and add `test_matching_pair_returns_hashes_stable_rows_and_zero_queries`. Assert both SHA-256 values, stable confirmation order, immutable tuples, an initially blocked result for blank approvals, `self.assertNumQueries(0)`, and unchanged `(Asset, AssetImportBatch, AssetImportIssue)` counts.

- [ ] **Step 2: Run the focused test to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_reviewed_asset_preflight.ReviewedAssetPreflightTests.test_matching_pair_returns_hashes_stable_rows_and_zero_queries --settings=config.test_settings --verbosity 2`

Expected: FAIL because `apps.assets.services.reviewed_asset_preflight` does not exist.

- [ ] **Step 3: Implement the frozen contracts, hashing, safe opening, exact sheet/header checks, and stored-row extraction**

Read each stream to bytes for hashing, then pass independent `io.BytesIO` objects to the shared reader. Call `reset_dimensions()` before bounded stored-row traversal. Always close both workbooks. Populate one approval shell per confirmation row and report blank approvals as blocking issues; do not implement the detailed business rules from Task 2 yet.

- [ ] **Step 4: Run the focused test to verify GREEN**

Run the Step 2 command.

Expected: PASS with zero queries and both input hashes populated.

- [ ] **Step 5: Add failing provenance regression tests**

Add:

- `test_changed_reordered_missing_or_extra_source_evidence_is_blocked` for `资产确认!A:P` and `重复冲突明细`;
- `test_source_evidence_compares_value_types_not_only_display_text` using `2024` versus `"2024"`;
- `test_understated_dimensions_do_not_hide_extra_rows` by understating both sheet dimensions before appending a row;
- `test_mismatched_pristine_reviewed_pair_is_blocked` using two independently generated pristine workbooks;
- `test_unsafe_or_wrong_sheet_workbook_raises_without_result` for macro/corrupt/renamed-sheet inputs.

- [ ] **Step 6: Run the provenance tests to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_reviewed_asset_preflight --settings=config.test_settings --verbosity 2`

Expected: FAIL because evidence comparison and mismatch diagnostics are incomplete.

- [ ] **Step 7: Implement exact evidence comparison and bounded diagnostics**

Compare values as `(type(value), value)` plus formula cell type, preserve row order, and emit one bounded issue per differing cell/row/header. Do not repair or align mismatched rows automatically. Workbook-level reader failures still raise `InvalidWorkbook`; evidence mismatches return a blocked result.

- [ ] **Step 8: Run the focused suite and asset regressions**

Run:

```bash
env DEBUG=true uv run python manage.py test apps.assets.tests.test_reviewed_asset_preflight --settings=config.test_settings --verbosity 1
env DEBUG=true uv run python manage.py test apps.assets.tests.test_source_preflight apps.assets.tests.test_source_remediation apps.common.tests.test_workbooks --settings=config.test_settings --verbosity 1
```

Expected: PASS; existing workbook safety and remediation behavior stay unchanged.

- [ ] **Step 9: Commit Task 1**

```bash
git add apps/assets/services/reviewed_asset_preflight.py apps/assets/tests/test_reviewed_asset_preflight.py
git commit -m "feat: compare reviewed asset workbook evidence"
```

### Task 2: Validate approvals and build the current-model projection

**Files:**
- Modify: `apps/assets/services/reviewed_asset_preflight.py`
- Modify: `apps/assets/tests/test_reviewed_asset_preflight.py`
- Modify: `apps/assets/services/imports.py:155-168,350-360`
- Modify: `apps/assets/tests/test_imports.py`

**Interfaces:**
- Produces from `apps.assets.services.imports`: `parse_commissioning_year(value: object) -> int | None`, replacing private `_parse_year` without changing importer behavior.
- `ReviewedAssetApproval` fields and types: `row_number: int`, `normalized_id: str`, `source_row_numbers: tuple[int, ...]`, `is_duplicate: bool`, `asset_code: str`, `parent_asset_code: str`, `name: str`, `model: str`, `manufacturer: str`, `serial_number: str`, `commissioning_value: object`, `commissioning_year: int | None`, `criticality: str`, `owner_name: str`, `location: str`, `description: str`, `model_mark: str`, `production_line: str`, `process: str`, and `review_note: str`.
- `ReviewedAssetApproval.import_values() -> tuple[object, ...]` returns values in `CHINESE_HEADERS` order for the renderer.
- Consumes the Task 1 evidence-clean result and preserves evidence issues when approval validation also finds problems.

- [ ] **Step 1: Write the failing valid-approval and projection test**

Add `test_complete_approvals_build_exact_current_model_projection`. Fill two review rows, assert `ready_for_import_preview`, exact `ReviewedAssetApproval` fields, stable order, `criticality_counts == (("A", 1), ("B", 1), ("C", 0))`, exact nine-value `import_values()`, and zero database queries/writes.

- [ ] **Step 2: Run the valid-approval test to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_reviewed_asset_preflight.ReviewedAssetPreflightTests.test_complete_approvals_build_exact_current_model_projection --settings=config.test_settings --verbosity 2`

Expected: FAIL because approval normalization and projection do not exist.

- [ ] **Step 3: Expose and reuse `parse_commissioning_year`, then implement required fields, A/B/C criticality, casefolded ID uniqueness, 255-character current-model limits, and stable projection**

Keep non-model approved text up to Excel's 32,767-character limit. Preserve raw commissioning approval in `commissioning_value` and store the parsed positive integer separately.

- [ ] **Step 4: Run the valid-approval and existing importer tests**

Run:

```bash
env DEBUG=true uv run python manage.py test apps.assets.tests.test_reviewed_asset_preflight.ReviewedAssetPreflightTests.test_complete_approvals_build_exact_current_model_projection --settings=config.test_settings --verbosity 2
env DEBUG=true uv run python manage.py test apps.assets.tests.test_imports --settings=config.test_settings --verbosity 1
```

Expected: PASS; existing import-year acceptance/rejection is unchanged.

- [ ] **Step 5: Add failing approval-boundary tests**

Add:

- `test_required_blank_duplicate_id_invalid_criticality_year_and_text_limits_block`;
- `test_duplicate_source_group_requires_review_note`;
- `test_blank_serial_requires_static_review_note` covering blank, whitespace, formula, and valid static notes;
- `test_blank_parent_is_accepted_and_counted_without_self_reference`;
- `test_parent_must_reference_approved_asset_and_cannot_self_reference_or_cycle`;
- `test_formula_approval_cells_block_but_formula_like_static_text_is_preserved`;
- `test_accepted_serial_exception_is_counted_and_does_not_invent_a_value`.

- [ ] **Step 6: Run the approval suite to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_reviewed_asset_preflight --settings=config.test_settings --verbosity 2`

Expected: FAIL on the new boundary assertions.

- [ ] **Step 7: Implement exception, formula, duplicate-note, and parent-graph validation**

Use a directed parent map over normalized approved IDs and deterministic DFS color states for self-reference/cycle detection. Formula cells are blocking even when a cached display value exists. A blank serial creates an accepted exception only with a nonblank static note; a blank parent is accepted and counted without an issue.

- [ ] **Step 8: Run focused and full asset suites**

Run:

```bash
env DEBUG=true uv run python manage.py test apps.assets.tests.test_reviewed_asset_preflight --settings=config.test_settings --verbosity 1
env DEBUG=true uv run python manage.py test apps.assets.tests --settings=config.test_settings --verbosity 1
```

Expected: PASS with no importer, register, remediation, or QR regression.

- [ ] **Step 9: Commit Task 2**

```bash
git add apps/assets/services/imports.py apps/assets/services/reviewed_asset_preflight.py apps/assets/tests/test_imports.py apps/assets/tests/test_reviewed_asset_preflight.py
git commit -m "feat: validate reviewed asset approvals"
```

### Task 3: Render successful and blocked four-sheet previews

**Files:**
- Create: `apps/assets/services/reviewed_asset_preview.py`
- Create: `apps/assets/tests/test_reviewed_asset_preview.py`

**Interfaces:**
- Consumes: `ReviewedAssetPreflight` and `ReviewedAssetApproval` from Task 2; `CHINESE_HEADERS` and the existing safe literal-text behavior.
- Produces: `IMPORT_PREVIEW_SHEET = "导入预览"`, `FULL_APPROVAL_SHEET = "完整批准资产"`, `PREFLIGHT_SUMMARY_SHEET = "预检摘要"`, `PREFLIGHT_ISSUES_SHEET = "预检问题"`.
- Produces: `build_reviewed_asset_import_preview(result: ReviewedAssetPreflight) -> bytes`.
- Successful first-sheet rows use exact `CHINESE_HEADERS` order. Blocked first sheet contains headers only.

- [ ] **Step 1: Write the failing successful-render test**

Add `test_successful_preview_contains_four_exact_sheets_and_preserves_all_approvals`. Assert exact sheet order, nine current-model columns/rows, all approval/note/provenance fields on `完整批准资产`, hashes and counts on `预检摘要`, a header-only issue sheet, no formulas/external links, and zero database changes.

- [ ] **Step 2: Run the successful-render test to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_reviewed_asset_preview.ReviewedAssetPreviewTests.test_successful_preview_contains_four_exact_sheets_and_preserves_all_approvals --settings=config.test_settings --verbosity 2`

Expected: FAIL because the preview renderer does not exist.

- [ ] **Step 3: Implement the four-sheet renderer**

Write only literal values. Reuse the existing illegal-XML replacement and spreadsheet formula-prefix neutralization behavior without mutating the frozen result. Freeze/filter data sheets, wrap text, include `未执行数据库导入`, and state which approved fields the current model cannot store.

- [ ] **Step 4: Run the successful-render test to verify GREEN**

Run the Step 2 command.

Expected: PASS.

- [ ] **Step 5: Add failing blocked and safety tests**

Add:

- `test_blocked_preview_has_header_only_import_sheet_and_bounded_issue_rows`;
- `test_preview_preserves_formula_like_text_as_literal_without_formulas`;
- `test_preview_records_blank_parent_and_serial_exception_counts`;
- `test_preview_rejects_cell_text_over_excel_limit`.

- [ ] **Step 6: Run the renderer suite to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_reviewed_asset_preview --settings=config.test_settings --verbosity 2`

Expected: FAIL until blocked and text-safety behavior is complete.

- [ ] **Step 7: Complete blocked rendering and cell-safety behavior**

Render one issue row per bounded service issue. Keep accepted exceptions distinguishable from blockers on the issues sheet or summary, and never populate `导入预览` unless `ready_for_import_preview` is true.

- [ ] **Step 8: Run renderer and remediation regressions**

Run:

```bash
env DEBUG=true uv run python manage.py test apps.assets.tests.test_reviewed_asset_preview --settings=config.test_settings --verbosity 1
env DEBUG=true uv run python manage.py test apps.assets.tests.test_source_remediation --settings=config.test_settings --verbosity 1
```

Expected: PASS.

- [ ] **Step 9: Commit Task 3**

```bash
git add apps/assets/services/reviewed_asset_preview.py apps/assets/tests/test_reviewed_asset_preview.py
git commit -m "feat: render reviewed asset import preview"
```

### Task 4: Add the atomic preview command without changing the existing command

**Files:**
- Create: `apps/assets/management/workbook_outputs.py`
- Modify: `apps/assets/management/commands/build_asset_remediation_workbook.py`
- Create: `apps/assets/management/commands/build_reviewed_asset_import_preview.py`
- Modify: `apps/assets/tests/test_remediation_command.py`
- Create: `apps/assets/tests/test_reviewed_asset_preview_command.py`

**Interfaces:**
- Moves unchanged behavior to `write_exclusive_output(path: Path, content: bytes) -> None` in `apps.assets.management.workbook_outputs`.
- Produces command: `python manage.py build_reviewed_asset_import_preview PRISTINE.xlsx REVIEWED.xlsx OUTPUT.xlsx`.
- Success: `Created import preview: <absolute path>`.
- Blocked: install the report, then raise `CommandError("Preflight blocked; report created: <absolute path>")`.
- Unsafe/missing/unreadable input or failed render: create no output.
- Existing/competing output: preserve it and raise `CommandError` containing `already exists`.

- [ ] **Step 1: Write failing command success and no-write tests**

Add `test_command_creates_reopenable_preview_with_zero_database_writes`. Assert success text, exact four sheets, no temporary files, and unchanged asset/import tables.

- [ ] **Step 2: Run the command success test to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_reviewed_asset_preview_command.ReviewedAssetPreviewCommandTests.test_command_creates_reopenable_preview_with_zero_database_writes --settings=config.test_settings --verbosity 2`

Expected: FAIL because the command does not exist.

- [ ] **Step 3: Extract the existing writer with no behavior change and implement the new command success path**

Move the writer and its direct tests; keep the existing remediation command's messages and failure semantics unchanged. The new command opens two regular files, passes names to the service, renders, and installs once.

- [ ] **Step 4: Run existing and new command success tests**

Run:

```bash
env DEBUG=true uv run python manage.py test apps.assets.tests.test_remediation_command --settings=config.test_settings --verbosity 1
env DEBUG=true uv run python manage.py test apps.assets.tests.test_reviewed_asset_preview_command.ReviewedAssetPreviewCommandTests.test_command_creates_reopenable_preview_with_zero_database_writes --settings=config.test_settings --verbosity 2
```

Expected: PASS; the original command remains unchanged externally.

- [ ] **Step 5: Add failing blocked, filesystem, and race tests**

Add:

- `test_blocked_command_installs_report_then_returns_nonzero`, reopening the report to prove header-only `导入预览`;
- `test_missing_or_unsafe_input_creates_no_output` for each input position;
- `test_existing_output_and_competing_install_are_preserved`;
- `test_partial_write_cleanup_removes_only_owned_temporary_file`;
- `test_unreadable_input_and_output_directory_fail_without_database_writes`.

- [ ] **Step 6: Run the command suite to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_reviewed_asset_preview_command --settings=config.test_settings --verbosity 2`

Expected: FAIL until blocked-report and filesystem behavior is complete.

- [ ] **Step 7: Implement blocked exit and complete filesystem handling**

Install the rendered blocked report first, verify exclusive installation succeeded, then raise the exact `CommandError`. Do not turn unsafe workbook errors into reports because input provenance is unavailable.

- [ ] **Step 8: Run both command suites and the full asset suite**

Run:

```bash
env DEBUG=true uv run python manage.py test apps.assets.tests.test_remediation_command apps.assets.tests.test_reviewed_asset_preview_command --settings=config.test_settings --verbosity 1
env DEBUG=true uv run python manage.py test apps.assets.tests --settings=config.test_settings --verbosity 1
```

Expected: PASS.

- [ ] **Step 9: Commit Task 4**

```bash
git add apps/assets/management/workbook_outputs.py apps/assets/management/commands/build_asset_remediation_workbook.py apps/assets/management/commands/build_reviewed_asset_import_preview.py apps/assets/tests/test_remediation_command.py apps/assets/tests/test_reviewed_asset_preview_command.py
git commit -m "feat: add reviewed asset preflight command"
```

### Task 5: Verify the approved 70-asset workbook and hand off the no-import result

**Files:**
- Modify: `STATUS.md`
- Create: `docs/handoffs/2026-12-11-reviewed-asset-import-preflight-handoff.md`
- Local ignored output: `artifacts/generated/TE_TPM_Database-import-preview.xlsx`

**Interfaces:**
- Consumes two authorized local inputs whose SHA-256 values are fixed by the spec: pristine `5038fe2810f2fd212e55f355d9a5d471f4313302d3f089162108024171fd9332` and reviewed `5a9ad198d4eeed63ca79cdef5aac7a1eb6f654551b5aba5b2552f36a86762d36`.
- Produces a git-ignored preview with 70 rows, 22 resolved duplicate groups, A=31/B=39/C=0, 70 blank parents, two accepted blank-serial exceptions, zero blocking issues, and no formulas.
- Preserves database counts before/after and records that no import is authorized.

- [ ] **Step 1: Verify the two authorized input hashes before running the command**

Run: `shasum -a 256 "$PRISTINE_REMEDIATION" "$REVIEWED_REMEDIATION"`

Expected: the exact two hashes in the Interfaces block, in input order. Stop without output on mismatch.

- [ ] **Step 2: Run the command against the real reviewed pair**

Run:

```bash
env DEBUG=true uv run python manage.py build_reviewed_asset_import_preview \
  "$PRISTINE_REMEDIATION" "$REVIEWED_REMEDIATION" \
  artifacts/generated/TE_TPM_Database-import-preview.xlsx
```

Expected: `Created import preview:` followed by the absolute ignored output path.

- [ ] **Step 3: Reopen and inspect the saved preview with a bounded verification command**

Run the following from the repository root:

```bash
env PREVIEW=artifacts/generated/TE_TPM_Database-import-preview.xlsx uv run python - <<'PY'
import hashlib
import os
from openpyxl import load_workbook

path = os.environ["PREVIEW"]
workbook = load_workbook(path, read_only=True, data_only=False)
try:
    assert workbook.sheetnames == ["导入预览", "完整批准资产", "预检摘要", "预检问题"]
    preview = workbook["导入预览"]
    full = workbook["完整批准资产"]
    summary = dict(workbook["预检摘要"].iter_rows(values_only=True))
    issues = workbook["预检问题"]
    formula_count = sum(
        1 for sheet in workbook for row in sheet.iter_rows() for cell in row
        if cell.data_type == "f"
    )
    assert preview.max_row == 71
    assert full.max_row == 71
    assert issues.max_row == 1
    assert summary["原始整改表 SHA-256"] == "5038fe2810f2fd212e55f355d9a5d471f4313302d3f089162108024171fd9332"
    assert summary["审核表 SHA-256"] == "5a9ad198d4eeed63ca79cdef5aac7a1eb6f654551b5aba5b2552f36a86762d36"
    assert (summary["关键度 A"], summary["关键度 B"], summary["关键度 C"]) == (31, 39, 0)
    assert summary["空父资产 ID"] == 70
    assert summary["空序列号例外"] == 2
    assert formula_count == 0
    print({"preview_rows": 70, "full_rows": 70, "issues": 0, "criticality": [31, 39, 0], "blank_parents": 70, "serial_exceptions": 2, "formulas": 0, "sha256": hashlib.sha256(open(path, "rb").read()).hexdigest()})
finally:
    workbook.close()
PY
```

Expected: the printed controls match the Interfaces block and include the output SHA-256.

- [ ] **Step 4: Write the handoff and update status**

Record implementation commits, exact commands/results, real input/output hashes and controls, zero database writes, ignored artifact path, remaining unsupported approved fields, and the requirement for a separate import/model-expansion decision.

- [ ] **Step 5: Run completion verification**

Run:

```bash
env DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 1
env DEBUG=true uv run python manage.py check --settings=config.test_settings
env DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings
git diff --check
./scripts/codex-check
```

Expected: full suite PASS; system check `0 silenced`; migration check `No changes detected`; diff check and `codex-check` PASS.

- [ ] **Step 6: Commit Task 5**

```bash
git add STATUS.md docs/handoffs/2026-12-11-reviewed-asset-import-preflight-handoff.md
git commit -m "docs: hand off reviewed asset preflight"
```

## Final Review and Finish

- [ ] Build the whole-branch review package from `e1bcf90` through the final head and run one fresh whole-branch review, with special attention to the five Review Focus cases, zero ORM access, blocked-report semantics, evidence type comparison, and exclusive output races.
- [ ] Re-grade findings by user effect. Fix Critical/Important findings in one TDD pass; ledger Minor findings without changing them.
- [ ] Re-run the full completion verification after any fix pass.
- [ ] Use `superpowers:finishing-a-development-branch`; pushing, opening a PR, or merging still requires explicit user authorization.
