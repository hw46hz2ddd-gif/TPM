# Reviewed Asset Import Preflight Design

## Intent

Turn an equipment-engineer-reviewed remediation workbook into an auditable,
normalized import preview without creating or changing any database row. This
is the safety gate between business review and a future, separately approved
database import.

The user chose the read-only preflight approach on 2026-12-11. The reviewed
workbook contains decisions for 70 unique assets, including explicit
resolutions for all 22 duplicate-ID groups, named owners, production
line/process mappings, and A/B/C criticality. Review completion does not
authorize an import.

## Goals

- Prove that the reviewed workbook was derived from the pristine remediation
  workbook without altering its source-evidence columns.
- Validate every approved field needed for the current equipment register and
  retain approved fields that the current `Asset` model cannot yet store.
- Produce a deterministic XLSX preview whose first sheet matches the existing
  equipment-import schema, while clearly labelling it as a preview rather than
  an authorized import.
- Produce a human-readable preflight summary and bounded issue list.
- Record input SHA-256 hashes and row/count controls so the exact review inputs
  remain attributable.
- Keep `Asset`, `AssetImportBatch`, `AssetImportIssue`, and every other database
  table unchanged.

## Non-goals

- No database import, staging-table load, model migration, or asset update.
- No web page, upload route, permission change, or production deployment.
- No automatic repair of missing approvals or silent choice among conflicting
  source candidates.
- No persistence of criticality, serial number, description, model mark, or
  parent hierarchy in the current `Asset` model.
- No maintenance-plan, checklist-applicability, factory-calendar, identity, or
  MES configuration.
- No claim that the preview workbook is approved for production import.

## Anti-goals

- Do not discard approved fields merely because the current database model has
  no matching column.
- Do not accept a reviewed workbook whose source evidence was edited, reordered,
  removed, or supplemented.
- Do not emit an apparently importable data sheet when blocking issues remain.
- Do not overwrite an existing output or leave a partial workbook after a
  failed write.

## Constraints

- Inputs are `.xlsx` files only and use the existing safe workbook reader.
- The pristine input is the generated remediation workbook before business
  approvals; the reviewed input is the separately saved approved copy.
- Both inputs must have exactly `说明与摘要`, `资产确认`, and `重复冲突明细` in
  that order.
- Formula cells, macros, external links, disguised templates, corrupt archives,
  ambiguous manifests, unsafe XML, and unreadable worksheets remain rejected.
- Source evidence in `资产确认!A:P` and the complete `重复冲突明细` sheet must
  match the pristine workbook cell-for-cell, including row order and value type.
- The output is written exclusively and atomically. Existing files are never
  replaced.
- Real workbooks and generated previews remain git-ignored.

## Approaches considered

### 1. Read-only reviewed-workbook preflight and normalized preview — selected

Validate the pristine/reviewed pair, transform approved values into the current
register schema, and emit an auditable preview workbook. This gives the team a
safe, repeatable gate and exposes model gaps before any database write.

Tradeoff: a later slice is still required to persist currently unsupported
approved fields and to authorize/import records.

### 2. Two-phase import with model expansion — deferred

Add database fields for the full approved record and implement preview plus an
explicit commit step. This preserves everything in one delivery but combines
schema design, migration, data validation, and database mutation. It is too
broad for the current approval.

### 3. Feed a reduced workbook directly to the existing importer — rejected

The existing importer writes immediately and supports only nine fields. It
would discard approved criticality, serial, description, model mark, parent
hierarchy, and exact review evidence, so it does not satisfy the audit or data
preservation goal.

## Proposed interface

Add a service that performs no ORM access:

```python
def preflight_reviewed_asset_workbook(
    pristine_file: BinaryIO,
    reviewed_file: BinaryIO,
    *,
    pristine_filename: str,
    reviewed_filename: str,
) -> ReviewedAssetPreflight:
    ...
```

`ReviewedAssetPreflight` is immutable and contains:

- both input SHA-256 hashes;
- normalized approved rows in stable source order;
- blocking issues and accepted exceptions;
- source, approved-row, duplicate-group, criticality, blank-parent, and
  blank-serial counts;
- a `ready_for_import_preview` Boolean that is true only when blocking issues
  are empty.

Add a pure renderer:

```python
def build_reviewed_asset_import_preview(result: ReviewedAssetPreflight) -> bytes:
    ...
```

Add a management command:

```text
python manage.py build_reviewed_asset_import_preview \
  PRISTINE_REMEDIATION.xlsx REVIEWED_REMEDIATION.xlsx OUTPUT.xlsx
```

The command reads both inputs, runs the service, renders one preview workbook,
and installs it atomically with exclusive creation. It prints either:

```text
Created import preview: <absolute path>
```

or, when blocking issues exist:

```text
Created blocked preflight report: <absolute path>
```

The blocked result returns a non-zero command outcome after the report is
successfully installed, so automation cannot mistake it for an import-ready
preview. Missing/unreadable inputs, unsafe workbooks, an existing output, and a
failed write produce no new or replaced output.

## Data flow

1. Safely open the pristine and reviewed workbooks with formulas unevaluated.
2. Verify workbook identity, sheet order, exact headers, row controls, and
   immutable source evidence.
3. Parse the reviewed approval columns without changing source values.
4. Validate completeness, uniqueness, allowed values, exception notes, and
   current-model projection rules.
5. Build an immutable result containing approved records, issues, exceptions,
   hashes, and count controls.
6. Render a preview/report workbook with no formulas or external links.
7. Atomically create the requested output and prove ORM table counts remain
   unchanged in tests and real-workbook verification.

## Approval validation

The `资产确认` sheet must retain the generated headers and contain exactly one
review row for every pristine confirmation row. Matching uses row position plus
`规范化 ID`; normalized approved Asset IDs must also be unique using the
existing trimmed Unicode `casefold()` rule.

Every row requires nonblank values for:

- `批准_Asset ID`
- `批准_设备名称`
- `批准_型号`
- `批准_制造商`
- `批准_投用日期`
- `批准_关键度`
- `批准_个人责任人`
- `批准_位置`
- `批准_描述`
- `批准_型号标记`
- `批准_生产线`
- `批准_工序`

`批准_关键度` accepts only `A`, `B`, or `C`. `批准_投用日期` must yield one
positive integer year using the existing import-year semantics; the normalized
year is stored separately in the result without rewriting the reviewed value.

`批准_父资产 ID` is optional in this slice. A blank parent is an accepted,
counted state and is not converted to a self-reference. A nonblank parent must
refer to another approved Asset ID and must not create a self-parent or cycle.

`批准_序列号` may be blank only when `审核备注` is nonblank. Such rows are
accepted exceptions, counted and copied to the full approved-record sheet, but
the preview never invents a serial number.

Every row whose pristine `是否重复` value is `是` requires a nonblank
`审核备注`. Review notes remain evidence; they are not parsed into business
logic. Formula cells in approvals or notes are blocking issues.

Any approval value longer than Excel's 32,767-character cell limit, or any
current-model text value longer than the existing 255-character database
limit, is blocking. Formula-like text is preserved as literal text using the
existing spreadsheet neutralization rule.

## Current-model projection

The preview uses the existing import headers and mapping:

| Preview field | Reviewed field |
| --- | --- |
| `设备编号` | `批准_Asset ID` |
| `设备名称` | `批准_设备名称` |
| `型号` | `批准_型号` |
| `位置` | `批准_位置` |
| `投用年份` | normalized year from `批准_投用日期` |
| `设备责任人` | `批准_个人责任人` |
| `所属产线` | `批准_生产线` |
| `所属工序` | `批准_工序` |
| `制造商` | `批准_制造商` |

This projection is information-preserving only for the current `Asset` model.
Unsupported approved fields remain in the same output workbook and are listed
in the summary so a later import design cannot silently lose them.

## Output workbook

The successful preview contains four sheets in this order:

1. `导入预览` — the exact nine-column current importer schema; one row per
   approved asset; no formulas. This sheet is populated only when there are no
   blocking issues.
2. `完整批准资产` — all fifteen approval/note fields, normalized year, source
   row references, and normalized ID. It preserves unsupported approved fields.
3. `预检摘要` — status, filenames, both SHA-256 hashes, row/count controls,
   unsupported-field notice, accepted-exception counts, and an explicit
   `未执行数据库导入` statement.
4. `预检问题` — severity, source row, Asset ID, field, original value, and
   reason. A successful preview retains only the header when no issues exist.

For a blocked preflight, `导入预览` contains headers only, while the remaining
sheets provide the full evidence and bounded issue list. The workbook contains
no formula, macro, external link, hidden import trigger, or database credential.

## Error and safety behavior

- Workbook-level safety failures stop before rendering and create no output.
- Business-validation failures produce a blocked report with a header-only
  `导入预览`, then return a non-zero command outcome.
- The issue list is bounded by the number of stored rows and relevant fields;
  declared worksheet dimensions do not cause unbounded traversal.
- The output path is exclusive. A write failure removes only the newly created
  partial file and never touches an existing file.
- The service and renderer do not import Django models and do not open a
  database transaction.

## Real-workbook acceptance evidence

The implementation will run against the exact pristine and reviewed files used
in the business review and record, without hard-coding these values into the
generic validator:

- pristine SHA-256:
  `5038fe2810f2fd212e55f355d9a5d471f4313302d3f089162108024171fd9332`;
- 70 approved assets;
- 22 explicitly resolved duplicate-ID groups;
- criticality counts A=31, B=39, C=0;
- 70 blank parent IDs accepted as pending hierarchy;
- 2 blank serial numbers accepted only with review notes;
- source-evidence columns unchanged;
- zero formulas;
- zero changes to `Asset`, `AssetImportBatch`, and `AssetImportIssue` counts.

The reviewed workbook itself remains outside Git. The generated preview also
remains under the repository's ignored artifact area or another explicit local
output path.

## Testing strategy

- Contract tests for immutable result types, exact mapping, stable order, and
  zero ORM access.
- Provenance tests for changed source cells, reordered/missing/extra rows,
  changed duplicate detail, and mismatched pristine/reviewed inputs.
- Approval tests for required blanks, duplicate IDs after casefolding,
  criticality values, year parsing, missing notes, parent references/cycles,
  text limits, formula cells, and formula-like literal text.
- Renderer tests for successful and blocked sheet contents, header-only blocked
  preview, hashes/counts, literal text, and absence of formulas/external links.
- Command tests for success, blocked non-zero outcome with retained report,
  unsafe inputs, missing source, overwrite refusal, concurrent output creation,
  and partial-write cleanup.
- Regression tests for the existing source preflight, remediation generator,
  equipment importer, register pages, shared workbook reader, and checklist
  catalog preflight.
- Full Django suite, system check, migration drift check, `git diff --check`,
  and `./scripts/codex-check` before completion.

## Builder decisions left open

- Exact dataclass decomposition and helper names, provided the public service
  and renderer contracts remain stable.
- Ordinary workbook styling that matches the existing remediation workbook and
  does not change the safety or data contract.
- Internal issue-code names; user-facing reasons must remain specific and
  attributable.
