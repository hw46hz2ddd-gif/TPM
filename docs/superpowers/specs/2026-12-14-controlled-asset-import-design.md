# Controlled Reviewed-Asset Import Design

**Date:** 2026-12-14

**Status:** Draft for user approval. This document authorizes neither implementation nor import execution.

## Intent

Install the already reviewed 70-asset baseline into the expanded `Asset` model and create one matching Version 1 `AssetApprovalSnapshot` per asset without losing approved values, overwriting existing records, or leaving a partial batch.

The import exists to turn the approved workbook evidence into the first operational asset baseline. It is not a general synchronization mechanism and does not authorize later workbook updates.

## Current state

- PR #11 merged the paired-workbook provenance preflight and four-sheet read-only preview.
- PR #12 merged the complete asset storage shape and Version 1 append-only approval evidence.
- `preflight_reviewed_asset_workbook` returns immutable approved rows, both input hashes, source-row provenance, control counts, blockers and accepted exceptions without ORM access.
- The classic nine-column importer writes immediately and cannot preserve the full approved record or approval evidence. It must not be reused for this batch.
- No reviewed row has been imported. Production data, identity, backup and deployment state remain unknown until execution readiness is established.

## Goals

1. Reuse the approved paired-workbook preflight as the only workbook parser and validation source.
2. Build an immutable, reviewable import plan whose canonical digest pins the exact inputs and mapped output.
3. Use create-only semantics: unrelated existing assets may remain, but any overlap with one of the 70 normalized approved Asset IDs blocks the whole batch.
4. Validate every asset, parent link and snapshot before writes begin.
5. Atomically create all planned assets, approval snapshots and one durable import-run record.
6. Recheck conflicts inside the transaction and rely on database uniqueness as the final concurrency guard.
7. Record hashes, plan digest, authorization/backup references, exact created counts and control totals without pretending an opaque reference proves approver identity.
8. Keep implementation approval and real execution approval separate.

## Non-goals

- Do not update, merge, reconcile, rename or delete an existing asset.
- Do not attach approval evidence to a pre-existing asset, even when its fields happen to match.
- Do not import from the nine-column preview sheet or the classic importer.
- Do not add a recurring workbook synchronization workflow.
- Do not infer parent links, owners, identities, maintenance plans, risk scores, checklist applicability, factory-calendar data or MES mappings.
- Do not expose approval evidence through a page, API, QR payload or export.
- Do not execute the real import as part of implementation or testing.
- Do not claim workbook hashes are digital signatures or that an authorization reference proves who approved the run.

## Anti-goals

- A technically successful run that silently overwrites an existing asset is a failure.
- A run that creates assets without matching snapshots, or snapshots without their full batch, is a failure.
- A retry that treats an already completed import as an idempotent success is a failure; replay must be detected and rejected explicitly.
- A command that can apply data from an unreviewed hash pair, a changed plan, SQLite, `DEBUG=true`, or an unverified backup state is a failure.
- A receipt file alone is not the authoritative audit record; the successful database transaction must contain durable evidence.

## Constraints

- Development baseline remains Python 3.12, Django 5.2 LTS and PostgreSQL 16.
- Production apply mode targets PostgreSQL only. SQLite remains available for fast tests and read-only planning tests.
- `asset_code_key` remains the trimmed Unicode `casefold()` identity key.
- Version 1 snapshot headers, tagged literals and semantic validation remain unchanged.
- The reviewed workbooks stay outside Git. Plan and receipt artifacts contain internal asset data and must also remain outside Git.
- The exact real input pair currently has these recorded controls:
  - pristine SHA-256 `5038fe2810f2fd212e55f355d9a5d471f4313302d3f089162108024171fd9332`;
  - reviewed SHA-256 `5a9ad198d4eeed63ca79cdef5aac7a1eb6f654551b5aba5b2552f36a86762d36`;
  - 70 approvals, 22 duplicate groups, A/B/C `31/39/0`, 70 blank parents and 2 accepted blank-serial exceptions.
- These values belong in the separately approved execution manifest, not as generic service constants.
- Production apply remains blocked until the schema is deployed, old writers are drained as required by the model handoff, and IT records a recoverable backup/reference and restore procedure.
- The deployment exposes a required, non-secret stable environment identifier. The execution manifest pins that identifier and the expected PostgreSQL database name so apply can reject an accidental target. The application cannot inspect the external change or backup systems to prove that their references are authentic or approved.

## Approaches considered

### 1. Create-only with zero approved-ID overlap — selected

Allow unrelated existing assets. Reject the entire plan or execution if any normalized approved Asset ID already exists, regardless of whether fields match. Never update existing assets.

This preserves existing data, keeps the approval snapshot tied only to records created from this reviewed batch, and makes conflict handling explicit. The tradeoff is that even one legitimate pre-created pilot asset requires a separate reconciliation decision before the batch can proceed.

### 2. Require an entirely empty asset database — rejected

Reject when any `Asset` or `AssetApprovalSnapshot` exists. This is simpler, but unrelated legitimate assets, demonstrations or earlier manual records would block the approved pilot unnecessarily.

### 3. Match and reconcile existing assets — rejected for this slice

Match by normalized ID, update compatible records and attach snapshots when values agree. This is flexible but requires business rules for field authority, historical edits, owner identity, audit attribution and mismatches. It would blur the create-only approval boundary and is a separate project.

## Delivery stages and authorization gates

### Stage A — implementation

Build the models, planning/apply services, management commands and synthetic tests. Do not open the real reviewed pair and do not write business assets during implementation verification.

Implementation begins only after this design is approved and an implementation plan is separately accepted.

### Stage B — execution readiness

Using separately authorized read-only access to the real pair, generate the exact plan artifact and verify production prerequisites. This stage performs database reads only and produces an executable or blocked plan.

Required evidence includes:

- exact workbook hashes and approved control totals;
- the planned canonical digest and ordered approved-ID digest;
- production database vendor and applied migration state;
- configured environment identifier and current PostgreSQL database name matching the execution manifest;
- zero overlapping approved IDs;
- absence of a prior import run or snapshot set for the same reviewed hash pair;
- database and snapshot counts before execution;
- deployed software revision;
- IT backup reference and restore-procedure reference;
- external authorization/change reference.

Generating a ready plan does not authorize apply.

### Stage C — execution

Execution requires a new explicit user authorization naming a newly generated executable plan, its digest and environment. The apply command reopens both workbook files, recomputes the plan, rechecks every prerequisite and writes only when the recomputed digest equals the approved digest. The command enforces the pinned environment identifiers and records the supplied external authorization reference; it does not claim to authenticate or interpret that external approval record.

## Data model

Add an append-only `AssetApprovalImportRun` model as the authoritative success receipt. Exact names may follow repository conventions, but the model must retain:

- UUID primary key;
- import schema version;
- unique canonical plan digest;
- pristine and reviewed SHA-256 values with a unique pair constraint;
- approval evidence schema version;
- authorization reference and backup reference as required opaque strings;
- pinned environment identifier and PostgreSQL database name;
- deployed software revision as a required opaque string;
- observed asset/snapshot counts before and after the transaction;
- exact created asset and snapshot counts;
- immutable control counts for approvals, duplicate groups, A/B/C, blank parents and blank serial exceptions;
- ordered imported-ID digest rather than a second editable copy of all asset fields;
- database-generated record timestamp created inside the successful transaction.

The run record is visible only if the whole transaction commits, so it represents only a successful transaction. Its timestamp is the database time when the row was inserted, not an exact PostgreSQL commit timestamp. Failed planning or apply attempts remain in operational command logs and create no database row.

Add a nullable, protected `import_run` relation from `AssetApprovalSnapshot` to the specialized run model for backward compatibility with existing tests/manual fixtures. The controlled import service requires this relation for every snapshot it creates. The run and imported snapshots use application-level append-only ORM guards consistent with the existing snapshot boundary.

The import-run model does not store or infer an authenticated approver. Until Task 5 identity/audit work exists, `authorization_reference` points to the external approved change record and is described only as a reference.

## Planning interface

The implementation should expose a read-only planning service with an immutable result, conceptually:

```python
def plan_controlled_asset_import(
    preflight: ReviewedAssetPreflight,
    manifest: ControlledAssetImportManifest,
    *,
    using: str,
) -> ControlledAssetImportPlan:
    ...
```

`ControlledAssetImportManifest` pins the expected input hashes, control totals, stable deployment environment identifier and PostgreSQL database name. It is execution-specific input, not a hard-coded constant. Authorization and backup references remain separately supplied opaque evidence because their external systems are outside the application's trust boundary.

`ControlledAssetImportPlan` contains:

- planner schema version;
- exact input hashes and manifest controls;
- stable ordered mapped assets with deterministic preassigned UUIDs;
- resolved parent UUIDs;
- complete Version 1 tagged approval payloads;
- stable ordered snapshot metadata;
- baseline database counts and all conflict findings;
- ordered imported-ID digest;
- canonical plan digest;
- `executable` Boolean that is true only when every blocker is absent.

Asset UUIDs are UUIDv5 values derived from a fixed, versioned import namespace plus the reviewed workbook hash and normalized asset ID. The namespace is part of the planner schema. The same approved inputs therefore produce the same UUIDs and digest on planning and apply; changing the UUID rule requires a planner-schema change.

The canonical digest is SHA-256 over canonical UTF-8 JSON with sorted object keys and stable list order. It covers every mapped asset field, UUID, parent UUID, snapshot payload, workbook hash, source/review rows, duplicate flag, control total, pinned environment identifier, PostgreSQL database name and planner schema version. It excludes volatile timestamps, database counts, live conflict findings, file paths, authorization references and backup references. Apply validates the supplied plan artifact, independently rebuilds the same deterministic content from the workbooks and manifest, and requires both canonical digests to equal the explicitly confirmed digest.

The full plan artifact contains internal business data. The plan command installs it atomically with exclusive creation and restrictive local permissions, under a git-ignored artifact path or another explicitly protected path.

A plan artifact with any blocker is permanently non-applicable, even if its content digest is otherwise unchanged. After a live conflict or readiness blocker is cleared, operators must generate a new executable artifact and obtain a new execution authorization for that artifact, digest and environment. Apply rejects a supplied artifact whose recorded `executable` value is false.

## Mapping rules

For each `ReviewedAssetApproval`, build one `Asset` with:

- `asset_code` and `asset_code_key` from the approved ID and existing normalization;
- `name`, `model`, `manufacturer`, `serial_number`, `criticality`, `owner_name`, `location`, `description`, `model_mark`, `production_line` and `process` from the approved normalized fields;
- `commissioning_value` from the shared operational commissioning-value normalizer;
- `commissioning_year` from the already validated positive year;
- a preassigned UUID primary key;
- `parent_id` resolved only to another UUID in the same plan.

For each asset, build one `AssetApprovalSnapshot` with:

- the same asset UUID and import-run relation;
- schema version 1;
- both input hashes;
- reviewed row number and strictly increasing source rows;
- duplicate flag;
- `serialize_approved_values(approval.raw_approval_values)`;
- normalized review note.

The plan validates the entire parent graph and every asset/snapshot relationship in memory before opening a write transaction. It must not rely on `bulk_create()` to discover business-invalid objects.

## Conflict policy

Planning and apply both collect all independently evaluable conflicts before returning a blocked result. Invalid mapped rows do not suppress ID/UUID, manifest, environment, schema, prior-hash or snapshot conflict scans; a prior-plan digest is checked only when a valid canonical plan can be constructed. The following block the entire batch:

- any approved `asset_code_key` already exists;
- the plan digest or pristine/reviewed hash pair already has an import-run record;
- any existing snapshot uses the same reviewed hash or same pristine/reviewed pair, indicating a prior or abnormal partial attempt;
- any planned ID, UUID, parent or snapshot relationship is duplicated or inconsistent;
- the manifest hash/count controls differ from preflight;
- preflight has any blocker or accepted controls differ from the manifest;
- the database schema or execution environment is not ready.

Unrelated existing assets and snapshots are allowed and are included only in observed before/after counts. Parent IDs in this batch may reference only another planned asset, never an unrelated existing asset.

## Apply transaction

The apply service receives the approved plan digest, authenticated artifact tag, recomputed executable plan, authorization reference, backup reference and software revision.

Before entering the transaction it verifies:

- `DEBUG` is false;
- the selected Django connection vendor is PostgreSQL;
- the configured stable environment identifier and `current_database()` match the manifest;
- the exact migration leaf required by the implementation is applied;
- required references are nonblank;
- recomputed canonical digest equals the explicitly confirmed plan digest.
- the HMAC-authenticated artifact tag equals the explicitly confirmed artifact tag.

Inside one `transaction.atomic(using=...)` block it:

1. Acquires PostgreSQL write-conflicting locks on the asset, snapshot and import-run tables in a fixed documented order. The separately recorded writer drain remains an operational prerequisite; the locks make the command fail-safe if another writer was missed.
2. Rechecks ID, UUID, prior-run, hash-pair and snapshot conflicts and captures the locked before counts.
3. Inserts prevalidated assets in topological parent order using bounded batches.
4. Creates the complete import-run record once, with the locked before counts, the now-observed asset after count, the expected snapshot after count and exact created/control counts. It is not updated later.
5. Inserts all snapshots through the guarded plain `bulk_create` path with the run relation set.
6. Queries the exact planned UUID/key set and verifies every asset and snapshot exists once with the expected run relation and hashes; it also verifies the locked global after counts equal the immutable run fields.
7. Commits only when every assertion succeeds.

Any exception rolls back the run, assets and snapshots together. The fixed-order table locks serialize controlled imports and hold unrelated writers until this short transaction completes; an unrelated insert is still permitted after commit. Unique, foreign-key and check constraints remain the final data-integrity guard.

The service never catches an integrity failure and continues. It converts known conflict failures to a bounded import error only after the transaction has rolled back.

## Commands and artifacts

Provide separate commands so planning cannot accidentally apply:

```text
python manage.py plan_reviewed_asset_import \
  PRISTINE.xlsx REVIEWED.xlsx MANIFEST.json PLAN.json
```

This command performs workbook validation and database reads only. It creates an exclusive plan artifact and exits nonzero when the plan is blocked.

```text
python manage.py apply_reviewed_asset_import \
  PRISTINE.xlsx REVIEWED.xlsx MANIFEST.json PLAN.json \
  --confirm-plan-digest <64-hex> \
  --confirm-artifact-tag <64-hex-hmac> \
  --authorization-reference <change-record> \
  --backup-reference <backup-record> \
  --software-revision <deployed-revision>
```

The apply command has no permissive force, overwrite, resume, ignore-conflict or update-existing option. It prints the committed import-run UUID and exact created counts only after commit.

Provide a read-only receipt export command:

```text
python manage.py export_reviewed_asset_import_receipt RUN_UUID OUTPUT.json
```

It reads the durable run plus linked snapshot controls and writes an exclusive, canonical JSON receipt. Receipt export failure cannot make a committed import ambiguous; the authoritative run remains queryable and export can be retried without rerunning import.

## Error and recovery behavior

- Unsafe/unreadable workbooks or preflight blockers stop before database reads beyond the conflict scan and create no executable plan.
- A blocked plan lists every overlapping ID and control mismatch without writing the database.
- A changed workbook, manifest, plan payload or planner schema changes/rejects the digest.
- A stale executable plan is harmless: apply recomputes it and rechecks live conflicts. A blocked plan is never promoted in place; it must be regenerated and separately authorized after the blocker clears.
- Any mid-transaction failure leaves assets, snapshots and the run absent.
- If the process loses its response after commit, operators query the unique plan digest or hash pair. They never retry apply blindly.
- After successful import, reversal is not a normal command. Recovery uses the pre-approved database restore procedure; application code does not delete approved assets/snapshots/run records.

## Security and privacy

- Plan and receipt artifacts are internal, git-ignored and created with restrictive permissions.
- Commands do not print full asset rows, review notes, workbook paths containing secrets, or database credentials.
- Database errors are normalized so operator output identifies the conflicting IDs/rule without leaking credentials or SQL.
- Approval evidence remains absent from public QR routes and current unauthenticated surfaces.
- The command records external authorization and backup references but does not claim to authenticate their authors.
- A nonblank backup reference is an application-enforced prerequisite, not proof of recoverability. The execution checklist requires an operator/IT verification outside the command's trust boundary.

## Testing strategy

Implementation follows TDD and uses synthetic workbook pairs by default.

Required coverage includes:

1. exact full-field mapping, commissioning normalization, tagged evidence and stable plan digest;
2. unrelated existing assets allowed with unchanged values;
3. one or many overlapping IDs block the whole plan, including exact field matches;
4. prior plan digest, hash pair or abnormal matching snapshots block replay;
5. manifest hash/count mismatch blocks planning;
6. parent resolution, topological ordering, unknown parent, self-parent and multi-level cycle handling;
7. prevalidation rejects every invalid object before a write transaction;
8. apply rejects `DEBUG=true`, non-PostgreSQL, missing migration/reference and digest mismatch;
9. forced failure after some asset inserts rolls back assets, snapshots and run;
10. forced failure during snapshot/run finalization rolls back the whole batch;
11. concurrent same-plan execution produces one committed run and one explicit replay/conflict failure;
12. unrelated concurrent inserts do not invalidate exact imported-set verification;
13. successful apply creates exactly one run, N assets and N linked snapshots with correct hashes/counts;
14. receipt export is deterministic and retryable without database mutation;
15. classic importer, forms, views, work orders, metrics, preflight and preview behavior remain green;
16. SQLite fast suite plus disposable PostgreSQL 16 migration, constraint, concurrency and full-suite verification;
17. system check, migration drift, full branch-range `git diff --check` and `./scripts/codex-check`.

No test or implementation verification opens the real reviewed pair or applies business rows without a separate authorization.

## Operational readiness checklist

Before Stage C, the execution handoff must record:

- approved plan digest and execution manifest;
- exact input file paths and hashes;
- deployment revision and applied migration evidence;
- PostgreSQL connection target without exposing credentials;
- old-writer drain/stop confirmation;
- backup identifier, timestamp and restore procedure/reference;
- external execution authorization reference;
- before counts and zero-overlap result;
- operator command with no shell history exposure of secrets;
- post-commit exact imported-set queries and exported receipt path;
- rollback/escalation owner if any prerequisite or assertion fails.

## Completion criteria

### Design completion

- This document passes an independent builder check.
- The user approves the create-only conflict policy, durable run evidence, two-stage plan/apply flow and execution gates.

### Implementation completion

- Models, migrations, services, commands and tests satisfy this design using synthetic data.
- SQLite and PostgreSQL verification pass.
- No real workbook is opened and no business asset row is written.
- An implementation handoff identifies the exact plan-generation authorization still required.

### Execution completion

- A separately approved real plan matches the fixed input hashes and controls.
- Production prerequisites and backup evidence are recorded.
- A separately authorized apply commits exactly 70 assets, 70 linked snapshots and one import-run record.
- Exact imported-set verification and receipt export pass.
- Any deviation is reported as an open failure, never treated as partial success.

## Builder calls left open

The implementation plan may choose module/file names, dataclass names, batching size, canonical JSON helper placement, error class names and test organization. It may not weaken create-only semantics, omit the durable run, accept an unconfirmed digest, allow SQLite/`DEBUG=true` apply, reuse the classic importer, update existing assets, or combine implementation approval with execution approval.
