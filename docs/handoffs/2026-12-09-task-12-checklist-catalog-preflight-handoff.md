# Task 12 checklist catalog preflight handoff

Verified on 2026-12-10 for the 2026-12-09 plan. Task 12 remains partial. No source or generated workbook was copied or modified, and no data was imported.

## Revision and scope

- Branch `codex/task12-checklist-catalog-preflight`. Pinned review base `c37d70e0103db1dbe06ca80866091075cb4a2657` (Task 9 PR #8 merge). The implementation clone uses a local repository as its origin. Its local `origin/main` resolves to `08906f6`, so use the pinned commit for comparisons.
- The original implementation checks cover the formal-worktree revision below. The documentation-only delivery commit can be identified with `git log -1 --format=%H --diff-filter=A -- docs/handoffs/2026-12-09-task-12-checklist-catalog-preflight-handoff.md`.
- No new Django model, migration, URL, command, permission or dependency. This delivery performed no push, merge or PR operation.

The corrected implementation was verified at `2e81b7808a7715db86f7e6bbfcf7773acdddda67` in the implementation clone. The original pre-fix formal-worktree revision was `17c5f611663bc153a8501c9a7f59498a797f271d`. Its tree matches implementation-clone commit `b76850317739e14e7d70621fc07648032ae4570f`, where the original checks ran. A checkout of the delivery branch can identify the tested source through `17c5f61` and its tree ID.

```text
$ git rev-parse 'b768503^{tree}' '17c5f61^{tree}'
88f27e75b96732e49b09fc4b3c9e0ec21d15eceb
88f27e75b96732e49b09fc4b3c9e0ec21d15eceb
```

## Interfaces

`apps.maintenance.checklist_catalog.preflight_checklist_catalog(uploaded_file, *, filename)` takes a seekable binary stream. It searches rows 1–25 of the named Daily, Weekly, Monthly and Other checklist worksheets for the three catalog headers. It returns frozen records with worksheet and row provenance, trimmed task ID and Chinese description, source cadence and normalized responsibility. Only the first row below the header may be skipped as a template, and only if all three catalog cells are formulas. Each catalog worksheet is read to its actual end. Formula ranges determine field provenance even when a range member appears as a string. Every formula-backed field after the template row is reported.

`candidates` retains each structurally valid row. `items` and all cadence and responsibility counts exclude every spelling of a duplicated ID after trimming and Unicode case folding. A missing sheet or any issue makes `is_valid` false. The remaining items can support diagnosis. Require a valid result before treating the catalog as usable.

`apps.common.workbooks.open_xlsx_workbook(uploaded_file, *, filename)` checks the extension and ZIP package, rejects macro markers, ambiguous content-type manifests and renamed Excel templates, and requires safe XML parsing. It opens the workbook read-only with formulas visible. A read failure, including either failed rewind, raises `WorkbookReadError`. A missing XML dependency reports the optional dependency group. The asset adapter continues to expose `InvalidWorkbook`. The catalog parser closes its workbook and has no ORM imports.

## Source workbook and database check

The source location comes from the [Task 9 handoff](2026-12-07-task-9-remediation-workbook-handoff.md). A single Django shell asserted the database was SQLite in memory before migrating it. The before/after tuples are counts for `Asset`, `AssetImportBatch` and `AssetImportIssue`, in order. SQL capture covered only the preflight call. Migration setup and the six count queries are outside that interval.

```bash
DEBUG=true ./.venv/bin/python manage.py shell --settings=config.test_settings --verbosity 0 <<'PY'
from collections import Counter
from pathlib import Path
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from apps.assets.models import Asset, AssetImportBatch, AssetImportIssue
from apps.maintenance.checklist_catalog import preflight_checklist_catalog

assert connection.vendor == "sqlite" and connection.settings_dict["NAME"] == ":memory:"
call_command("migrate", verbosity=0, interactive=False)
models = (Asset, AssetImportBatch, AssetImportIssue)
before = tuple(model.objects.count() for model in models)
handoff = Path("docs/handoffs/2026-12-07-task-9-remediation-workbook-handoff.md")
source_line = next(line for line in handoff.read_text().splitlines() if line.startswith("- Source, read-only:"))
path = Path(source_line.split("`")[1])
with path.open("rb") as source, CaptureQueriesContext(connection) as queries:
    result = preflight_checklist_catalog(source, filename=path.name)
after = tuple(model.objects.count() for model in models)
print(f"discovered_sheet_names={result.discovered_sheet_names}")
print(f"missing_sheet_names={result.missing_sheet_names}")
print(f"is_valid={result.is_valid}")
print(f"candidate_count={result.candidate_count}")
print(f"item_count={result.item_count}")
print("cadence_counts=" + str({k.value: v for k, v in result.cadence_counts.items()}))
print("responsible_counts=" + str({"operator": result.operator_count, "maintenance": result.maintenance_count}))
print(f"issues={len(result.issues)}")
print("issue_reasons=" + str(dict(Counter(i.reason for i in result.issues))))
for sheet in result.discovered_sheet_names:
    rows = [i.row_number for i in result.issues if i.sheet_name == sheet and i.reason == "目录字段不能使用公式。"]
    if rows:
        print(f"{sheet}: formula_fields={len(rows)}, rows={min(rows)}..{max(rows)}")
print(f"database_counts_before={before}")
print(f"database_counts_after={after}")
print(f"preflight_sql_statements={len(queries)}")
PY
```

```text
discovered_sheet_names=('Checklist - Daily', 'Checklist - Weekly', 'Checklist - Monthly', 'Checklist - Other')
missing_sheet_names=()
is_valid=False
candidate_count=0
item_count=0
cadence_counts={'daily': 0, 'weekly': 0, 'monthly': 0, 'other': 0}
responsible_counts={'operator': 0, 'maintenance': 0}
issues=511
issue_reasons={'检查表没有静态目录项。': 4, '目录字段不能使用公式。': 507}
Checklist - Daily: formula_fields=96, rows=12..43
Checklist - Weekly: formula_fields=75, rows=12..36
Checklist - Monthly: formula_fields=48, rows=12..27
Checklist - Other: formula_fields=288, rows=12..107
database_counts_before=(0, 0, 0)
database_counts_after=(0, 0, 0)
preflight_sql_statements=0
```

The three row-11 anchors on each sheet cover columns A, B and C through the final row shown above. An independent read of the worksheet rows found no populated catalog fields after those ranges. The earlier count of 169 treated the displayed array results as static text. The source workbook was opened only in binary read mode.

## Remaining decisions

Task 9 equipment-engineer review of the 70 candidate assets remains the business-data priority. Task 12 requires an authoritative static catalog or a separately approved source change before any item can be used. The equipment engineer must also decide which tasks apply to each device and specify the actual cadence or condition for applicable `other` items. No decision was inferred from workbook formatting, calendar columns or formulas. Select and approve a bounded follow-up before building persistence, templates or plans, work orders, UI/API, permissions, reminders, calendar data or MES integration. The current evidence does not authorize publication, scheduling or import.

## Final review verification

The following checks ran successfully against the corrected implementation. The Django commands used `export DEBUG=true UV_CACHE_DIR=/private/tmp/task12-uv-cache`.

| Check | Command | Result |
|---|---|---|
| Catalog and shared reader | `uv run python manage.py test apps.maintenance.tests.test_checklist_catalog apps.common.tests.test_workbooks --settings=config.test_settings --verbosity 1` | 16 passed |
| Asset regressions | `uv run python manage.py test apps.assets --settings=config.test_settings --verbosity 1` | 55 passed |
| Full Django suite | `uv run python manage.py test --settings=config.test_settings --verbosity 1` | 215 passed |
| System check | `uv run python manage.py check --settings=config.test_settings` | No issues (0 silenced) |
| Migration drift | `uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings` | No changes detected |
| Whitespace | `git diff --check` | Exit 0 |
| Project structure | `./scripts/codex-check` | PASS |

## Original pre-fix verification transcript

Each command ran separately using the existing virtual environment in the implementation clone. Output below preserves the combined stdout and stderr order. All commands exited 0.

### Catalog tests

```text
$ DEBUG=true ./.venv/bin/python manage.py test apps.maintenance.tests.test_checklist_catalog --settings=config.test_settings --verbosity 2
Creating test database for alias 'default' ('file:memorydb_default?mode=memory&cache=shared')...
Found 6 test(s).
Operations to perform:
  Synchronize unmigrated apps: core, messages, staticfiles
  Apply all migrations: admin, assets, auth, contenttypes, sessions, workorders
Synchronizing apps without migrations:
  Creating tables...
    Running deferred SQL...
Running migrations:
  Applying contenttypes.0001_initial... OK
  Applying auth.0001_initial... OK
  Applying admin.0001_initial... OK
  Applying admin.0002_logentry_remove_auto_add... OK
  Applying admin.0003_logentry_add_action_flag_choices... OK
  Applying assets.0001_initial... OK
  Applying assets.0002_asset_import_batch... OK
  Applying contenttypes.0002_remove_content_type_name... OK
  Applying auth.0002_alter_permission_name_max_length... OK
  Applying auth.0003_alter_user_email_max_length... OK
  Applying auth.0004_alter_user_username_opts... OK
  Applying auth.0005_alter_user_last_login_null... OK
  Applying auth.0006_require_contenttypes_0002... OK
  Applying auth.0007_alter_validators_add_error_messages... OK
  Applying auth.0008_alter_user_username_max_length... OK
  Applying auth.0009_alter_user_last_name_max_length... OK
  Applying auth.0010_alter_group_name_max_length... OK
  Applying auth.0011_update_proxy_permissions... OK
  Applying auth.0012_alter_user_first_name_max_length... OK
  Applying sessions.0001_initial... OK
  Applying workorders.0001_initial... OK
  Applying workorders.0002_workorder_state_version... OK
  Applying workorders.0003_repairdetails... OK
  Applying workorders.0004_workorderclassification...test_chart_sheet_does_not_satisfy_required_catalog_worksheet (apps.maintenance.tests.test_checklist_catalog.ChecklistCatalogPreflightTests.test_chart_sheet_does_not_satisfy_required_catalog_worksheet) ... ok
test_keeps_duplicate_candidates_out_of_consumable_items_without_database_writes (apps.maintenance.tests.test_checklist_catalog.ChecklistCatalogPreflightTests.test_keeps_duplicate_candidates_out_of_consumable_items_without_database_writes) ... ok
test_parses_valid_catalog_and_skips_adjacent_formula_templates (apps.maintenance.tests.test_checklist_catalog.ChecklistCatalogPreflightTests.test_parses_valid_catalog_and_skips_adjacent_formula_templates) ... ok
test_reports_invalid_static_rows_and_non_template_formulas (apps.maintenance.tests.test_checklist_catalog.ChecklistCatalogPreflightTests.test_reports_invalid_static_rows_and_non_template_formulas) ... ok
test_reports_missing_sheets_and_invalid_catalog_headers (apps.maintenance.tests.test_checklist_catalog.ChecklistCatalogPreflightTests.test_reports_missing_sheets_and_invalid_catalog_headers) ... ok
test_unreadable_catalog_worksheet_raises_workbook_read_error (apps.maintenance.tests.test_checklist_catalog.ChecklistCatalogPreflightTests.test_unreadable_catalog_worksheet_raises_workbook_read_error) ... ok

----------------------------------------------------------------------
Ran 6 tests in 0.049s

OK
Destroying test database for alias 'default' ('file:memorydb_default?mode=memory&cache=shared')...
 OK
System check identified no issues (0 silenced).
```

### Asset regressions

```text
$ DEBUG=true ./.venv/bin/python manage.py test apps.assets --settings=config.test_settings --verbosity 1
Creating test database for alias 'default'...
.......................................................
----------------------------------------------------------------------
Ran 55 tests in 0.261s

OK
Destroying test database for alias 'default'...
Found 55 test(s).
System check identified no issues (0 silenced).
```

### Full Django suite

```text
$ DEBUG=true ./.venv/bin/python manage.py test --settings=config.test_settings --verbosity 1
Creating test database for alias 'default'...
.................................................................................................................................................................................................................
----------------------------------------------------------------------
Ran 209 tests in 0.813s

OK
Destroying test database for alias 'default'...
Found 209 test(s).
System check identified no issues (0 silenced).
```

### Django system check

```text
$ DEBUG=true ./.venv/bin/python manage.py check --settings=config.test_settings
System check identified no issues (0 silenced).
```

### Migration drift

```text
$ DEBUG=true ./.venv/bin/python manage.py makemigrations --check --dry-run --settings=config.test_settings
No changes detected
```

### Whitespace

```text
$ git diff --check
```

No output.

### Project structure

```text
$ ./scripts/codex-check
codex-check: PASS (/Users/louiswang/Maintenance/task12-sdd/TPM)
```

## Original pre-fix verification through uv

The five commands below ran separately at implementation-clone commit `bbb1cf5`, after the documentation-only delivery. All five exited 0. The `env UV_CACHE_DIR=/private/tmp/task12-uv-cache` wrapper selects a writable cache. Each invocation uses `uv run python` with `DEBUG=true` and the same in-memory Django test settings as the direct-interpreter runs above.

### Catalog tests through uv

```text
$ DEBUG=true env UV_CACHE_DIR=/private/tmp/task12-uv-cache uv run python manage.py test apps.maintenance.tests.test_checklist_catalog --settings=config.test_settings --verbosity 2
Creating test database for alias 'default' ('file:memorydb_default?mode=memory&cache=shared')...
Found 6 test(s).
Operations to perform:
  Synchronize unmigrated apps: core, messages, staticfiles
  Apply all migrations: admin, assets, auth, contenttypes, sessions, workorders
Synchronizing apps without migrations:
  Creating tables...
    Running deferred SQL...
Running migrations:
  Applying contenttypes.0001_initial... OK
  Applying auth.0001_initial... OK
  Applying admin.0001_initial... OK
  Applying admin.0002_logentry_remove_auto_add... OK
  Applying admin.0003_logentry_add_action_flag_choices... OK
  Applying assets.0001_initial... OK
  Applying assets.0002_asset_import_batch... OK
  Applying contenttypes.0002_remove_content_type_name... OK
  Applying auth.0002_alter_permission_name_max_length... OK
  Applying auth.0003_alter_user_email_max_length... OK
  Applying auth.0004_alter_user_username_opts... OK
  Applying auth.0005_alter_user_last_login_null... OK
  Applying auth.0006_require_contenttypes_0002... OK
  Applying auth.0007_alter_validators_add_error_messages... OK
  Applying auth.0008_alter_user_username_max_length... OK
  Applying auth.0009_alter_user_last_name_max_length... OK
  Applying auth.0010_alter_group_name_max_length... OK
  Applying auth.0011_update_proxy_permissions... OK
  Applying auth.0012_alter_user_first_name_max_length... OK
  Applying sessions.0001_initial... OK
  Applying workorders.0001_initial... OK
  Applying workorders.0002_workorder_state_version... OK
  Applying workorders.0003_repairdetails... OK
  Applying workorders.0004_workorderclassification...test_chart_sheet_does_not_satisfy_required_catalog_worksheet (apps.maintenance.tests.test_checklist_catalog.ChecklistCatalogPreflightTests.test_chart_sheet_does_not_satisfy_required_catalog_worksheet) ... ok
test_keeps_duplicate_candidates_out_of_consumable_items_without_database_writes (apps.maintenance.tests.test_checklist_catalog.ChecklistCatalogPreflightTests.test_keeps_duplicate_candidates_out_of_consumable_items_without_database_writes) ... ok
test_parses_valid_catalog_and_skips_adjacent_formula_templates (apps.maintenance.tests.test_checklist_catalog.ChecklistCatalogPreflightTests.test_parses_valid_catalog_and_skips_adjacent_formula_templates) ... ok
test_reports_invalid_static_rows_and_non_template_formulas (apps.maintenance.tests.test_checklist_catalog.ChecklistCatalogPreflightTests.test_reports_invalid_static_rows_and_non_template_formulas) ... ok
test_reports_missing_sheets_and_invalid_catalog_headers (apps.maintenance.tests.test_checklist_catalog.ChecklistCatalogPreflightTests.test_reports_missing_sheets_and_invalid_catalog_headers) ... ok
test_unreadable_catalog_worksheet_raises_workbook_read_error (apps.maintenance.tests.test_checklist_catalog.ChecklistCatalogPreflightTests.test_unreadable_catalog_worksheet_raises_workbook_read_error) ... ok

----------------------------------------------------------------------
Ran 6 tests in 0.046s

OK
Destroying test database for alias 'default' ('file:memorydb_default?mode=memory&cache=shared')...
 OK
System check identified no issues (0 silenced).
```

### Asset regressions through uv

```text
$ DEBUG=true env UV_CACHE_DIR=/private/tmp/task12-uv-cache uv run python manage.py test apps.assets --settings=config.test_settings --verbosity 1
Creating test database for alias 'default'...
.......................................................
----------------------------------------------------------------------
Ran 55 tests in 0.259s

OK
Destroying test database for alias 'default'...
Found 55 test(s).
System check identified no issues (0 silenced).
```

### Full Django suite through uv

```text
$ DEBUG=true env UV_CACHE_DIR=/private/tmp/task12-uv-cache uv run python manage.py test --settings=config.test_settings --verbosity 1
Creating test database for alias 'default'...
.................................................................................................................................................................................................................
----------------------------------------------------------------------
Ran 209 tests in 0.820s

OK
Destroying test database for alias 'default'...
Found 209 test(s).
System check identified no issues (0 silenced).
```

### Django system check through uv

```text
$ DEBUG=true env UV_CACHE_DIR=/private/tmp/task12-uv-cache uv run python manage.py check --settings=config.test_settings
System check identified no issues (0 silenced).
```

### Migration drift through uv

```text
$ DEBUG=true env UV_CACHE_DIR=/private/tmp/task12-uv-cache uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings
No changes detected
```
