# Asset Remediation Workbook Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate a safe, read-only three-sheet XLSX that lets the equipment engineer resolve the Task 9 source-workbook conflicts and missing approvals without importing assets.

**Architecture:** Extend the existing source preflight result with immutable source candidates while preserving its counts and issue contract. A new service renders those candidates into the approved workbook layout, and a Django management command provides a controlled filesystem entry point with exclusive output creation. Real equipment data remains in a git-ignored generated-artifact directory and never enters the database.

**Tech Stack:** Python 3.12, Django 5.2 LTS, `openpyxl`, `defusedxml`, Django `TestCase`, `uv`

**Spec:** `docs/superpowers/specs/2026-12-07-asset-remediation-workbook-design.md`

## Global Constraints

- Read only the named `MD_Equipment` sheet from `.xlsx`; keep macro rejection, formula non-evaluation, `defusedxml`, and the known placeholder-row rule.
- Preserve entered `Asset ID` casing in source evidence and group only by the existing trimmed Unicode `casefold()` key.
- Keep every `批准_` column and `审核备注` blank; source candidate values never become approvals.
- Do not infer named owners, criticality, production line, process, or canonical values for a duplicate group.
- Do not create or update `Asset`, `AssetImportBatch`, `AssetImportIssue`, or any other database row.
- Do not add a web route, authentication behavior, production dependency, formula, macro, external link, or unapproved validation list.
- Refuse to overwrite an existing output file and remove a newly created partial output if writing fails.
- Generated real-data workbooks live under git-ignored `artifacts/generated/` and are never committed.

## Review Focus

- Blank `Asset ID` rows must remain individually traceable by source row and must not collapse into one synthetic asset; Task 2 tests this.
- Whitespace/case variants of the same nonblank `Asset ID` must form one confirmation row while preserving every raw spelling and source row; Task 2 tests this.
- External strings beginning with `=`, `+`, `-`, or `@` must reopen as literal text rather than Excel formulas; Task 2 tests this.
- Dates, numbers, booleans, repeated values, and XML-illegal control characters must render deterministically without crashing or hiding a distinct candidate; Task 2 tests this.
- Existing output paths and mid-write failures must preserve the existing file and leave no misleading partial workbook; Task 3 tests this.

---

## File Structure

- Modify `apps/assets/services/imports.py`: expose immutable source candidates and available headers from the existing source-workbook parsing pass; preserve preflight behavior.
- Create `apps/assets/services/source_remediation.py`: group candidates and render the three-sheet XLSX as bytes.
- Modify `apps/assets/tests/test_source_preflight.py`: pin the expanded candidate contract and behavior-preserving preflight results.
- Create `apps/assets/tests/test_source_remediation.py`: verify workbook content, safety, grouping, and zero database writes.
- Create `apps/assets/management/__init__.py` and `apps/assets/management/commands/__init__.py`: register the management-command package.
- Create `apps/assets/management/commands/build_asset_remediation_workbook.py`: validate paths, call the service, and create the output exclusively.
- Create `apps/assets/tests/test_remediation_command.py`: verify command success, overwrite refusal, and failed-write cleanup.
- Modify `.gitignore`: ignore `/artifacts/generated/`.
- Modify `STATUS.md`, `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`, and `docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md`: record the delivered review artifact and remaining business approval gate.

### Task 1: Expose typed source candidates without changing preflight results

**Files:**
- Modify: `apps/assets/services/imports.py:83-309`
- Modify: `apps/assets/tests/test_source_preflight.py`

**Interfaces:**
- Consumes: `_read_workbook(uploaded_file: BinaryIO, filename: str)`, `_is_blank(value)`, `_cell_at(row, column_index)`, and `normalize_asset_code(value: str) -> str`.
- Produces: `SOURCE_ASSET_HEADERS: tuple[str, ...]`, `SourceAssetCandidate`, `SourceAssetPreflight.available_headers: tuple[str, ...]`, and `SourceAssetPreflight.candidates: tuple[SourceAssetCandidate, ...]` for Task 2.
- Preserves: `preflight_source_asset_workbook(uploaded_file: BinaryIO, *, filename: str) -> SourceAssetPreflight`, its existing issue order, counts, placeholder exclusion, and zero-write behavior.

- [ ] **Step 1: Write failing candidate-contract tests**

Add `test_exposes_source_candidates_without_changing_preflight_counts` and assert:

```python
self.assertEqual(result.available_headers, SOURCE_HEADERS)
self.assertEqual([candidate.row_number for candidate in result.candidates], [3, 4, 5])
self.assertEqual(result.candidates[0].asset_id, "A-1")
self.assertEqual(result.candidates[0].asset_id_key, "a-1")
self.assertEqual(result.candidates[0].asset_name, "Pump A")
self.assertEqual(result.candidates[0].department_owner, "ASSY")
self.assertEqual(result.candidate_row_count, 3)
self.assertEqual(result.distinct_asset_count, 2)
self.assertEqual(Asset.objects.count(), 0)
```

Add `test_preflight_keeps_its_three_required_header_contract` using a workbook that has only `Asset ID`, `Criticality`, and `Department/Owner`; assert it still succeeds and absent candidate fields are `None` rather than making the preflight stricter.

- [ ] **Step 2: Run the focused tests to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_source_preflight --settings=config.test_settings --verbosity 1`

Expected: FAIL because `SourceAssetPreflight` has no `available_headers` or `candidates` and `SourceAssetCandidate` does not exist.

- [ ] **Step 3: Implement the typed candidate contract**

In `apps/assets/services/imports.py`, define `SOURCE_ASSET_HEADERS` in the exact source-column order from the spec and:

```python
@dataclass(frozen=True)
class SourceAssetCandidate:
    row_number: int
    asset_id: str
    asset_id_key: str
    parent_asset_id: object
    asset_name: object
    asset_model: object
    manufacturer: object
    serial_number: object
    commissioning_date: object
    criticality: object
    department_owner: object
    physical_location: object
    asset_description: object
    asset_model_mark: object
```

Add the two produced fields to `SourceAssetPreflight`. Build one candidate per non-placeholder source row in the same parsing pass. Require only the existing three preflight headers; use `None` for an absent non-required source column.

- [ ] **Step 4: Run the focused tests to verify GREEN**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_source_preflight --settings=config.test_settings --verbosity 1`

Expected: PASS; existing counts, issue ordering, placeholder behavior, new candidates, and zero writes are all proven.

- [ ] **Step 5: Run the asset regression suite**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests --settings=config.test_settings --verbosity 1`

Expected: PASS with no existing import, view, model, QR, or preflight regression.

- [ ] **Step 6: Commit Task 1**

```bash
git add apps/assets/services/imports.py apps/assets/tests/test_source_preflight.py
git commit -m "refactor: expose source asset candidates"
```

### Task 2: Render the safe three-sheet remediation workbook

**Files:**
- Create: `apps/assets/services/source_remediation.py`
- Create: `apps/assets/tests/test_source_remediation.py`

**Interfaces:**
- Consumes: `SOURCE_ASSET_HEADERS`, `SourceAssetCandidate`, `SourceAssetPreflight`, `InvalidWorkbook`, and `preflight_source_asset_workbook(...)` from Task 1.
- Produces: `build_source_asset_remediation_workbook(uploaded_file: BinaryIO, *, filename: str) -> bytes` for Task 3.
- Produces constants: `SUMMARY_SHEET = "说明与摘要"`, `CONFIRMATION_SHEET = "资产确认"`, `DUPLICATE_SHEET = "重复冲突明细"`, and the exact blank approved-column headers from the spec.

- [ ] **Step 1: Write the failing workbook-structure test**

Create `test_builds_three_sheet_workbook_with_blank_approval_columns`. Use the existing synthetic source fixture and assert after reopening the returned bytes with `data_only=False`:

- sheet names are exactly `说明与摘要`, `资产确认`, `重复冲突明细`;
- the summary contains candidate `3`, distinct `2`, duplicate groups `1`, extra rows `1`, missing criticality `2`, and owner review `3`;
- `资产确认` has a header plus two nonblank-ID rows, stable `a-1`, `b-2` ordering, source rows `3\n4` for `a-1`, and every `批准_`/`审核备注` cell blank;
- `重复冲突明细` has a header plus source rows 3 and 4;
- both data sheets freeze at `A2`, filter their complete used ranges, and wrap candidate/detail text;
- `Asset`, `AssetImportBatch`, and `AssetImportIssue` counts remain zero.

- [ ] **Step 2: Write failing grouping and full-header tests**

Add these tests:

- `test_casefold_variants_share_one_confirmation_row_and_preserve_raw_ids`: `" A-1 "` and `"a-1"` become one row, while both display values and both row numbers remain visible.
- `test_blank_asset_ids_remain_separate_unresolved_rows`: two blank-ID source rows produce two confirmation rows keyed for display as `缺少 ID（源行 3）` and `缺少 ID（源行 4）`; they do not increase `distinct_asset_count`.
- `test_remediation_requires_all_twelve_source_headers`: omitting `Serial Number` raises `InvalidWorkbook` naming the missing remediation header, while Task 1's preflight-only test still succeeds with its three required headers.

- [ ] **Step 3: Write failing cell-safety and mixed-type tests**

Add:

- `test_external_formula_prefixes_reopen_as_literal_text`: values beginning `=`, `+`, `-`, and `@` reopen with `cell.data_type == "s"` and the visible text preserved with a leading apostrophe where needed.
- `test_candidate_values_are_deduplicated_and_rendered_deterministically`: repeated equal values appear once; distinct date, integer, float, and boolean values remain distinguishable in source order.
- `test_xml_illegal_control_characters_are_replaced_with_visible_safe_text`: illegal XML control characters are replaced with `�` rather than crashing or dropping the rest of the value.

- [ ] **Step 4: Run Task 2 tests to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_source_remediation --settings=config.test_settings --verbosity 1`

Expected: FAIL because `apps.assets.services.source_remediation` and its builder do not exist.

- [ ] **Step 5: Implement grouping, safe text, and workbook rendering**

Implement the exact produced interface. Group nonblank IDs by `asset_id_key`; treat each blank ID as its own unresolved group keyed by row number. Preserve candidate values in source-row order while removing exact duplicate rendered values. Determine conflict fields by fields with more than one distinct nonblank rendered value.

Before writing an external string, replace XML-illegal control characters with `�` and prefix strings whose left-trimmed value begins with `=`, `+`, `-`, or `@` with `'`. Do not emit formulas.

Create the three sheets and exact columns from the spec. Freeze row 1 and enable an auto-filter on both data sheets; wrap source-candidate cells; leave every approval cell as `None`. Save to `io.BytesIO`, close the workbook, and return bytes.

- [ ] **Step 6: Run Task 2 tests to verify GREEN**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_source_remediation --settings=config.test_settings --verbosity 1`

Expected: PASS; structure, grouping, blank IDs, full-header validation, cell safety, mixed types, and zero writes are proven.

- [ ] **Step 7: Run the asset regression suite**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests --settings=config.test_settings --verbosity 1`

Expected: PASS.

- [ ] **Step 8: Commit Task 2**

```bash
git add apps/assets/services/source_remediation.py apps/assets/tests/test_source_remediation.py
git commit -m "feat: build asset remediation workbook"
```

### Task 3: Add the exclusive-output management command

**Files:**
- Create: `apps/assets/management/__init__.py`
- Create: `apps/assets/management/commands/__init__.py`
- Create: `apps/assets/management/commands/build_asset_remediation_workbook.py`
- Create: `apps/assets/tests/test_remediation_command.py`
- Modify: `.gitignore`

**Interfaces:**
- Consumes: `build_source_asset_remediation_workbook(uploaded_file: BinaryIO, *, filename: str) -> bytes` from Task 2.
- Produces command: `python manage.py build_asset_remediation_workbook SOURCE.xlsx OUTPUT.xlsx`.
- Produces internal helper: `_write_exclusive_output(path: Path, content: bytes) -> None`, which creates exactly one new output and removes it if the write fails.
- Success output: `Created remediation workbook: <absolute output path>`.
- Failure behavior: missing/unreadable source or `InvalidWorkbook` becomes `CommandError`; existing output is unchanged; a failed new write removes its partial output.

- [ ] **Step 1: Write the failing command success test**

Add `test_command_creates_reopenable_workbook_without_database_writes`. Use `TemporaryDirectory`, write the synthetic source, call the command, and assert:

- stdout contains `Created remediation workbook:` and the resolved output path;
- the output exists and reopens with the exact three sheets;
- all three asset-table counts remain zero.

- [ ] **Step 2: Write failing filesystem-safety tests**

Add:

- `test_command_refuses_to_overwrite_existing_output`: precreate output with sentinel bytes, expect `CommandError` containing `already exists`, and assert sentinel bytes remain unchanged.
- `test_command_missing_source_creates_no_output`: expect `CommandError` and no output path.
- `test_command_removes_partial_output_when_write_fails`: patch `_write_exclusive_output` with a side effect that creates the exclusive file and raises `OSError`; expect `CommandError` and assert the output path no longer exists.

- [ ] **Step 3: Run command tests to verify RED**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_remediation_command --settings=config.test_settings --verbosity 1`

Expected: FAIL because the management command does not exist.

- [ ] **Step 4: Implement the command and artifact ignore rule**

Create the package files and command. Resolve both paths, require a regular readable source file, build bytes before creating the destination, and create the output with exclusive mode. If writing fails after creation, unlink only that newly created output before raising `CommandError`.

Add `/artifacts/generated/` to `.gitignore`. Do not create a tracked sample containing real equipment data.

- [ ] **Step 5: Run command tests to verify GREEN**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests.test_remediation_command --settings=config.test_settings --verbosity 1`

Expected: PASS.

- [ ] **Step 6: Run the asset suite and Django system check**

Run: `env DEBUG=true uv run python manage.py test apps.assets.tests --settings=config.test_settings --verbosity 1`

Expected: PASS.

Run: `env DEBUG=true uv run python manage.py check --settings=config.test_settings`

Expected: `System check identified no issues`.

- [ ] **Step 7: Commit Task 3**

```bash
git add .gitignore apps/assets/management apps/assets/tests/test_remediation_command.py
git commit -m "feat: add remediation workbook command"
```

### Task 4: Verify the real workbook and hand off the review artifact

**Files:**
- Create locally, git-ignored: `artifacts/generated/TE_TPM_Database-remediation.xlsx`
- Modify: `STATUS.md`
- Modify: `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`
- Modify: `docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md`

**Interfaces:**
- Consumes: Task 3 management command and the actual user-supplied `TE_TPM_Database.xlsx` attachment.
- Produces: a local review artifact with 70 nonblank-ID confirmation rows and duplicate details for 22 groups / 30 extra rows; no source or generated workbook is committed.
- Precondition: resolve the current user-supplied workbook to an absolute readable path and store it in task-specific shell variable `TPM_SOURCE_WORKBOOK_PATH`. If the attachment is no longer accessible, stop Task 4 and ask the user to attach it again; synthetic fixtures cannot satisfy this task.

- [ ] **Step 1: Run the management command on the actual workbook**

Create the ignored output directory and run:

```bash
mkdir -p artifacts/generated
env DEBUG=true uv run python manage.py build_asset_remediation_workbook "$TPM_SOURCE_WORKBOOK_PATH" artifacts/generated/TE_TPM_Database-remediation.xlsx --settings=config.test_settings
```

Expected: command exits 0 and prints the absolute created output path. The source workbook remains unchanged.

- [ ] **Step 2: Verify the real preflight counts and output layout**

Run a read-only Django shell check using `preflight_source_asset_workbook` and `openpyxl.load_workbook(..., read_only=True, data_only=False)`.

Expected:

- candidate rows `100`, distinct nonblank IDs `70`, duplicate groups `22`, extra duplicate rows `30`;
- missing criticality `100`, owner review `100`, owner values `ASSY`, `GRI`, `PUN`;
- confirmation sheet has one header plus 70 nonblank-ID asset rows, plus any separately traceable blank-ID rows if present;
- duplicate sheet has one header plus all rows belonging to the 22 duplicate groups;
- every `批准_` and `审核备注` cell is blank;
- no cell has formula data type `f`.

- [ ] **Step 3: Verify zero database writes**

Run the same real generation against the test settings with before/after counts for `Asset`, `AssetImportBatch`, and `AssetImportIssue`.

Expected: all before/after counts are equal.

- [ ] **Step 4: Update durable project status**

Record that the remediation workbook generator is implemented and the real review artifact is generated locally. Preserve these open gates: equipment-engineer approval of duplicate resolutions, criticality, named personal owners, production line/process and other confirmed fields; separately approved controlled transformation/import; Task 5 inputs remain tentative/deferred.

- [ ] **Step 5: Run full finite verification**

Run: `env DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 1`

Expected: PASS with zero failures.

Run: `env DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings`

Expected: `No changes detected`.

Run: `git diff --check`

Expected: exit 0 with no output.

Run: `./scripts/codex-check`

Expected: `codex-check: PASS`.

- [ ] **Step 6: Confirm real data is untracked**

Run: `git status --short --ignored artifacts/generated/TE_TPM_Database-remediation.xlsx`

Expected: the workbook is shown only as ignored (`!!`) and never staged.

- [ ] **Step 7: Commit Task 4 documentation**

```bash
git add STATUS.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md docs/handoffs/2026-12-03-work-order-core-continuation-handoff.md
git commit -m "docs: hand off asset remediation workbook"
```

- [ ] **Step 8: Prepare final review evidence**

Report the generated workbook's absolute path, the exact real-source counts, all verification results, remaining approval gates, and the fact that no device data or workbook was committed or imported.
