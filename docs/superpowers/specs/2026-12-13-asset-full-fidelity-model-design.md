# Asset full-fidelity model expansion design

## Intent

Expand the equipment register so it can represent every business field approved in the reviewed 70-asset workbook without silently losing data. Keep the reviewed-workbook evidence separate from mutable operational fields so the system can later prove what was approved at import time.

This design prepares the schema for a later controlled import. It does not authorize or implement that import.

## Why now

The reviewed asset preflight merged through PR #11 and proved that the approved workbook contains 70 valid asset records with zero blocking issues. The current `Asset` model can persist only the nine-column import projection. It cannot persist parent hierarchy, serial number, criticality, the exact approved commissioning value, description, model mark, review notes, or source-row provenance.

The current approved data also demonstrates why the missing fields need explicit semantics:

- all 70 parent IDs are intentionally blank;
- two serial numbers are intentionally blank and explained by review notes;
- the 68 nonblank serial numbers contain only 65 case-insensitive distinct values, so serial number is not a unique identifier;
- eight model-mark values differ from the existing `model` field;
- 22 approvals combine more than one source row, with at most four source rows for one asset;
- all current approved commissioning values are four-digit year strings, but the evidence model must not assume future reviewed values will always be year-only;
- 24 approvals contain review notes.

## Goals

1. Add operational fields to `Asset` for every approved business value that is currently unsupported.
2. Preserve existing `Asset` rows and all current form, importer, work-order, query, and QR behavior.
3. Represent parent hierarchy as an actual protected self-reference rather than an unvalidated text code.
4. Preserve reviewed-workbook hashes, source rows, exact approved literals, duplicate-resolution status, and review notes in a separate approval snapshot.
5. Provide database constraints for rules the database can enforce and explicit service/model validation for graph and evidence rules it cannot.
6. Make migration rollback and mixed-version deployment risks explicit before implementation.

## Non-goals

- Do not import the approved 70 assets.
- Do not add a reviewed-asset import command or feed the preview into the existing importer.
- Do not change existing asset create/edit forms, list/detail pages, APIs, permissions, QR routes, or work-order behavior in this slice.
- Do not replace the current nine-column XLSX importer or expand its template.
- Do not map `owner_name` to production identities or roles.
- Do not add maintenance plans, checklist applicability, risk scores, factory-calendar data, or MES mappings.
- Do not delete or clean up the merged feature branch or worktree.

## Anti-goals

- Do not make up values for existing assets during migration.
- Do not use serial number as a unique key.
- Do not collapse `model_mark` into `model`.
- Do not store source evidence only as editable fields on `Asset`.
- Do not claim tamper-proof audit guarantees against direct database administrators; this design provides application-level append-only evidence, not cryptographic database immutability.
- Do not make new fields globally required merely because the reviewed 70-asset set supplies them. Existing and manually created assets must remain valid until a separately approved completeness policy exists.

## Constraints

- Python 3.12, Django 5.2 LTS, PostgreSQL 16, and the existing SQLite test settings remain the development baseline.
- `asset_code` remains the business identifier, with the existing trimmed Unicode-casefold key and UUID primary key.
- Existing work orders protect their referenced assets.
- Current production data is unknown. The migration must work when `Asset` already contains rows.
- The main checkout contains user-owned changes and must not be used or cleaned without reconciliation.
- The reviewed preflight and generated preview remain read-only evidence. No database write is authorized by this design.

## Approaches considered

### 1. Operational fields on `Asset` plus a separate approval snapshot — selected

Add the missing values needed by normal equipment queries directly to `Asset`. Store reviewed-workbook provenance and the exact approved record in a one-to-one `AssetApprovalSnapshot`.

This keeps routine asset queries simple, prevents provenance from being mistaken for editable business data, and gives a later controlled import a clear atomic target. It adds one join only when approval evidence is requested.

### 2. Put operational values and provenance directly on `Asset`

This is the smallest schema change, but normal edits would blur the difference between the current asset record and the value originally approved. It would also add workbook hashes and source-row structures to every routine asset query. Rejected because audit evidence and mutable operational state have different lifecycles.

### 3. Put every extended value in a separate detail model

This minimizes changes to the current table, but almost every meaningful asset view, form, filter, import, and work-order query would need a join. The data is conceptually part of the asset, not an optional subsystem. Rejected because it increases operational complexity without improving the approval boundary.

## Proposed data model

### `Asset` additions

Add these fields while retaining all existing fields unchanged:

| Field | Type and default | Meaning and rule |
|---|---|---|
| `parent` | nullable/blank self `ForeignKey`, `PROTECT`, `related_name="children"` | Approved parent asset. Empty is a deliberate valid state. A parent asset cannot be deleted while children reference it. |
| `serial_number` | `CharField(max_length=255, blank=True, default="")` | Manufacturer serial text. Blank is valid. It is deliberately non-unique. |
| `criticality` | `CharField(max_length=1, choices=A/B/C, blank=True, default="")` | Approved A/B/C criticality. Empty means not yet recorded for legacy/manual records, not low criticality. |
| `commissioning_value` | `CharField(max_length=255, blank=True, default="")` | Exact normalized text of the approved commissioning value. `commissioning_year` remains the operational numeric year used by existing code. |
| `description` | `TextField(blank=True, default="")` | Approved equipment description. |
| `model_mark` | `CharField(max_length=255, blank=True, default="")` | Approved model-mark value, independent of `model`. |

Do not add `review_note` or source rows to `Asset`; those belong to the approval snapshot.

The migration leaves every new field empty or `NULL` for existing rows. It does not derive `commissioning_value` from `commissioning_year`, because doing so would falsely imply reviewed-source provenance. The existing `commissioning_year` stays required and unchanged.

### Criticality choices and constraints

Add an `Asset.Criticality` text-choice enum:

- `""` — not recorded;
- `A` — A;
- `B` — B;
- `C` — C.

Add a named database check constraint allowing only `""`, `A`, `B`, or `C`. The later reviewed import must reject an empty value even though the general model permits it for compatibility.

### Parent constraints

Add a named database check preventing `parent_id == id`. Longer cycles cannot be expressed portably as a database check. Model/service validation must reject cycles by walking ancestors, while the later controlled import must validate the entire proposed parent graph before any row is written.

The current approved set has no parent links, so this migration creates no relationship rows.

### `AssetApprovalSnapshot`

Add a one-to-one approval-evidence model:

| Field | Type | Meaning |
|---|---|---|
| `asset` | one-to-one to `Asset`, primary key, `PROTECT`, `related_name="approval_snapshot"` | The asset created from this reviewed approval. The snapshot prevents deletion of its approved asset. |
| `schema_version` | `PositiveSmallIntegerField(default=1)` | Version of the tagged JSON evidence schema. |
| `pristine_sha256` | `CharField(max_length=64)` | Exact pristine remediation-workbook hash. |
| `reviewed_sha256` | `CharField(max_length=64)` | Exact reviewed-workbook hash. |
| `review_row_number` | `PositiveIntegerField()` | Row number in the reviewed confirmation sheet. |
| `source_row_numbers` | `JSONField()` | Ordered list of positive source row numbers. Multiple rows are preserved. |
| `was_duplicate` | `BooleanField()` | Whether business review resolved a duplicate-ID group. |
| `approved_values` | `JSONField()` | Versioned, tagged representation of all approved headers and literal values in stable header order. |
| `review_note` | `TextField(blank=True, default="")` | Exact normalized review-note text used to justify exceptions or resolutions. |
| `created_at` | `DateTimeField(auto_now_add=True)` | Time the approval snapshot was installed. |

The snapshot is one-to-one because this slice represents the single reviewed baseline that authorizes initial creation. A future re-review/version-history workflow is outside scope and must not overwrite the baseline snapshot; if later required, it will introduce an explicit versioned review model rather than mutating this record.

### Tagged approved-value representation

`approved_values` uses a documented schema rather than an untyped dictionary. Version 1 stores an ordered list of entries:

```json
{
  "headers": ["批准_Asset ID", "批准_父资产 ID"],
  "values": [
    {"type": "string", "value": "A-001"},
    {"type": "blank", "value": null}
  ]
}
```

The Version 1 `headers` list is exactly this stable order and includes the review note:

1. `批准_Asset ID`
2. `批准_父资产 ID`
3. `批准_设备名称`
4. `批准_型号`
5. `批准_制造商`
6. `批准_序列号`
7. `批准_投用日期`
8. `批准_关键度`
9. `批准_个人责任人`
10. `批准_位置`
11. `批准_描述`
12. `批准_型号标记`
13. `批准_生产线`
14. `批准_工序`
15. `审核备注`

The Version 1 tagged literals are canonical JSON objects:

- blank: `{"type": "blank", "value": null}`;
- string: `{"type": "string", "value": "<exact string>"}`;
- integer: `{"type": "integer", "value": <JSON integer>}`;
- decimal: `{"type": "decimal", "value": "<plain decimal string>"}`; use a string so JSON floating-point conversion cannot change the value;
- boolean: `{"type": "boolean", "value": true|false}`;
- date: `{"type": "date", "value": "YYYY-MM-DD"}`;
- datetime: `{"type": "datetime", "value": "<ISO-8601 datetime>"}` with available seconds, microseconds, and offset retained.

The serializer rejects non-finite numeric values, formulas, unsupported Python/openpyxl value types, header changes, and header/value length mismatches. It never falls back to `str()` for an unknown type. Decimal values are rendered without exponent notation; trailing fractional zeros present in a `Decimal` value are retained, while an openpyxl `float` is first converted through `Decimal(str(value))`.

`审核备注` intentionally appears both in the immutable tagged payload and the dedicated `review_note` column. The tagged entry preserves evidence type/value; `review_note` supports bounded application access. Snapshot validation requires the existing trimmed-text normalization of the tagged value to equal `review_note`. It likewise requires the normalized `批准_Asset ID` tagged value to equal the related asset's `asset_code_key`.

The snapshot therefore retains exact reviewed literals and their types while the operational `Asset` fields retain normalized application values.

### Commissioning-value normalization

`commissioning_value` is produced by one shared normalization helper; callers do not improvise conversions:

- blank/`None` becomes `""`;
- string values are trimmed at both ends and otherwise preserved;
- integers become base-10 ASCII;
- finite decimal/float values become a plain decimal without exponent notation, with insignificant trailing fractional zeros removed (`2020.0` becomes `"2020"`);
- dates become ISO `YYYY-MM-DD`;
- datetimes become ISO-8601 with available seconds, microseconds, and offset retained;
- booleans, non-finite numbers, formulas, and unsupported values are rejected.

This operational normalization does not replace evidence fidelity: `approved_values` retains the tagged reviewed type/value. The current numeric `commissioning_year` continues to be derived and validated separately.

## Validation and write boundary

This slice adds model-level semantics but no import path.

- `Asset.full_clean()` rejects invalid criticality, self-parenting, and detectable ancestor cycles.
- Database constraints enforce criticality membership and direct self-parenting.
- Serial number remains non-unique and may be blank.
- Snapshot validation requires lowercase 64-character hexadecimal hashes, a positive review row, a non-empty strictly increasing list of positive unique source rows, the declared evidence schema version, stable headers, supported type tags, and an approved asset code matching the related asset after existing normalization. Source-row order is evidence and is never reordered or canonicalized after preflight.
- Snapshot creation and later controlled asset import must occur through a dedicated service, not through the classic nine-column importer.
- Application code treats the snapshot as append-only across every supported ORM path. Creation is allowed once. Instance updates/deletes, `QuerySet.update()`, `QuerySet.delete()`, `bulk_update()`, `update_or_create()` updates, and conflict-updating bulk operations are rejected by model and custom manager/queryset guards and are not exposed through forms or views. Plain `bulk_create()` may be used only by the future dedicated service after full batch validation; conflict-ignore and conflict-update modes are rejected. This does not protect against privileged direct SQL and is not presented as such.

`bulk_create`, `QuerySet.update`, and direct SQL can bypass model validation. The future controlled import service must fully validate the 70-record batch before entering one transaction, then write only already validated objects. Database constraints remain the final guard for rules they can express.

## Migration strategy

Use one schema migration after tests define the expected model state:

1. Add the nullable parent relation and the five blank-compatible scalar fields to `Asset`.
2. Add the criticality and self-parent named constraints.
3. Create `AssetApprovalSnapshot` and its indexes/constraints.
4. Perform no `RunPython` data backfill and no asset-row creation.

All new scalar fields have migration-safe defaults only to keep existing rows valid. The implementation must inspect the generated migration to ensure Django does not retain unnecessary database defaults.

Rollback removes the empty snapshot table, constraints, relation, and fields. Once a later import writes full-fidelity data, reversing this migration would be destructive and must no longer be treated as a normal rollback. That future import plan must establish its own backup and recovery gate.

### Mixed-version deployment risk

This is an on-premises modular monolith, so schema and application deployment must be coordinated. Before applying `assets.0003`, drain and stop every old application writer. The new non-null columns intentionally have no retained database defaults; an `assets.0002` process can still read after migration but cannot insert an `Asset` because it does not supply those columns. Apply the migration, deploy/restart every process with the new code, and only then resume writes. No new code may require the snapshot until the later controlled import slice is deployed.

## Compatibility behavior

- Existing `AssetForm` fields and requiredness remain unchanged.
- Existing list, detail, search, QR, work-order, metrics, and classic XLSX-import behavior remain unchanged.
- Existing tests that instantiate `Asset` with only current fields continue to pass because all additions are optional.
- `Asset.objects.bulk_create()` in the classic importer continues to work without specifying new fields.
- No owner identity mapping is introduced; `owner_name` remains text.
- The new model and fields are documented in the current-model data dictionary after implementation.

## Test design

Implementation must begin with failing tests and cover at least:

1. legacy asset creation succeeds without any new value;
2. serial numbers may be blank, duplicated, and case variants;
3. criticality accepts empty/A/B/C and rejects every other value at model and database boundaries;
4. parent `PROTECT` behavior, direct self-parent rejection, and multi-level cycle rejection;
5. `model_mark` remains independent of `model`;
6. `commissioning_value` preserves normalized text without changing `commissioning_year`;
7. snapshot validates hashes, strictly increasing source rows, schema version, the complete Version 1 header list, every tagged literal representation, review-note consistency, and normalized asset-code agreement;
8. a snapshot cannot be created twice, updated, deleted, bulk-updated, conflict-upserted, or changed through queryset mutation paths;
9. snapshot `PROTECT` blocks deletion of its approved asset;
10. the schema migration preserves a pre-existing asset unchanged and creates no snapshot or imported asset;
11. current forms, views, classic importer, work orders, metrics, and full Django suite remain green;
12. migration drift, Django system check, `git diff --check`, and `./scripts/codex-check` pass.

PostgreSQL verification is required for the named database constraints and migration behavior; SQLite remains useful for the normal fast suite but is not the only migration evidence.

## Failure handling

- A migration failure must leave existing asset data intact; no data migration runs in this slice.
- Validation errors identify the specific field or evidence rule and do not partially create a snapshot.
- Parent-cycle checks must report the involved asset codes without recursing indefinitely.
- Invalid tagged evidence is rejected before saving.
- No fallback converts unknown evidence types to strings silently.

## Security and privacy

Review notes and provenance may contain internal operational context. They are not added to public QR payloads or unauthenticated routes. This slice exposes no new UI or API. Later display or export requires an explicit authorization decision.

Workbook hashes establish identity of the reviewed inputs but are not signatures and do not prove who approved them. Production approver identity and authorization remain blocked on Task 5.

## Delivery boundaries and completion criteria

This model-expansion slice is complete only when:

- the model, migration, constraints, validation, and approval-snapshot tests pass;
- a pre-existing asset survives forward migration with current values unchanged and empty new fields;
- no asset or snapshot row is created from the reviewed workbook;
- PostgreSQL migration and constraint verification passes;
- the existing full suite and project checks pass;
- the data dictionary, `STATUS.md`, and a handoff state that controlled import remains unauthorized.

After this slice, the next separate decision is the controlled-import design: how the already verified 70 approvals are atomically mapped into the expanded schema and snapshots, how conflicts with any then-existing assets are handled, and what production backup/acceptance evidence is required.

## Builder calls left open

The implementation plan may choose test module organization, helper names, exact constraint names within project naming conventions, and the internal tagged-JSON serializer structure. It may not change field semantics, add an import, expose provenance, infer legacy values, or weaken the separate-approval boundary.
