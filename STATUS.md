# Project Status

Status: equipment-register local slice implemented; production readiness remains open
Last updated: 2026-12-01

## Current baseline

- Cloned the user-selected public repository `hw46hz2ddd-gif/TPM` on branch `main`.
- The remote contains only `README.md` and `LICENSE`; no application stack, code, tests, or build commands are present.
- Added project context templates and copied the approved requirements and task backlog into this repository.
- GitHub connector reports read-only repository access; work is local and will not be pushed.
- Drafted a Django/PostgreSQL modular-monolith architecture proposal and completed an independent builder check.
- User approved the architecture design and confirmed the failure-date and attachment decisions.
- Drafted the first implementation plan for project skeleton and `/healthz/` liveness endpoint.
- Selected Python 3.12, Django 5.2 LTS, PostgreSQL 16, and uv as the local project baseline; production compatibility remains for IT confirmation.
- Added the runnable Django project skeleton with environment-based settings and PostgreSQL as its business database.
- Added `GET /healthz/`, returning only `{"status":"ok"}` without checking PostgreSQL or MES; non-GET requests receive HTTP 405.
- Added the `apps.assets` equipment register: stable UUID asset profiles, manually validated create/edit forms, case-insensitive asset-code uniqueness, and code/name/location search.
- Added an optional-dependency XLSX template and import workflow with row/file issues, atomic all-or-nothing inserts, preserved import batches, and downloadable CSV reports.
- Added profile-only SVG QR routes; the QR payload is the full profile URL and carries no equipment fields.
- Production QR links now require a configured canonical `ASSET_PUBLIC_ORIGIN`; request Host/port headers cannot redirect generated QR labels.

## Next task

Complete the pending business-data and IT decisions in backlog tasks 1–5 before expanding core models and audit/identity work in tasks 7–8. Device pilot data and actual factory Excel headers are still needed for pilot acceptance.

## Blockers

- Factory IT must confirm production compatibility and dependency sourcing before deployment; the local development baseline is recorded in `docs/decisions/ADR-001-runtime-baseline.md`.
- IT must approve sourcing/installing optional `openpyxl`, `segno`, and `defusedxml` in production and set the import upload-size limit; no unapproved limit is hard-coded.
- Production still needs the approved identity/roles/audit design, canonical `ASSET_PUBLIC_ORIGIN`, and proxy/TLS host configuration; the register is not ready for production access until tasks 5, 7, and 8 are complete.
- The user explicitly deferred MES interface/mapping details until later. Risk factor categories, 1–5 scale, all available non-MES factor anchors (including regulatory, subject to current factory standards), provisional calculation, 50% likelihood / 50% consequence weight, four grade levels with boundaries (low [1,2), medium [2,3), high [3,4), very high [4,5]), 12-month review cadence, early-review triggers, and configuration authority are confirmed. Only the equipment-engineer role may configure scoring rules; IT admins are read-only by default and changes require an audit trail. Missing required factors remain visible and produce dimension-only provisional scores; combined score/formal grade stay hidden until factors are complete. MES runtime/cycle anchors remain deferred until the source is known. Pilot calibration and final scoring-rule approval remain open; identity and operations targets still require actual IT parameters.
- Historical failures use the rolling 12-month window; for complete records, 0/1/2/3/4+ valid unplanned failures score 1/2/3/4/5. A valid failure is equipment function failure or performance degradation requiring maintenance intervention, whether or not production stops. Planned maintenance and inspection rectification are excluded; duplicate reports merge; false/withdrawn reports are excluded with a required reason. Confirmed reasons: duplicate (linked to primary), no fault reproduced/equipment normal, data entry error, reporter withdrew, request canceled, or other with a required note. Operators report facts, maintenance staff assign the final event type and reason, and foremen review it before closure. Core work-order state, submission, acceptance, closure, withdrawal, and notification rules are confirmed; actual per-equipment plans, checklist applicability, source data, and implementation remain open.
- The user confirmed the work-order states and flow: new orders start pending; maintenance staff move pending → in progress → awaiting acceptance; the foreman closes or returns the order to in progress with a required reason; maintenance staff may withdraw from pending or in progress with a reason. Closed and withdrawn are terminal.
- Failure time fields confirmed: discovery time is required; occurrence time may be marked unknown when undetermined; if production stopped, stop and recovery times are required and recovery must not precede the stop; with no production stop, both downtime fields stay blank.
- Failure-repair submission and closure rules confirmed: repair actions and treatment result are required before awaiting acceptance; the cause must be recorded or explicitly marked “未查明/待分析”. If equipment operation is restored and required repair records are complete, the foreman may close the work order while cause analysis continues as a traceable follow-up. Implementation is still pending.
- Unresolved-cause follow-up ownership, target, and reminders confirmed: the original maintenance worker performs the analysis, the equipment engineer reviews the conclusion, and the foreman closes the follow-up. Target completion is within 10 working days after the original work order closes, using the official factory calendar; the target is not mandatory and does not affect the closed work order. After the target is exceeded, send weekly in-system reminders to the original maintenance worker and equipment engineer, visible to the foreman, until closure.
- Work-order creation notification confirmed: immediately send one in-system notification to the equipment owner when a maintenance, repair, or rectification work order is created. If the owner is missing, keep the work order in the pending queue and immediately notify the foreman and equipment engineer.
- When an owner is later assigned to a pending work order that lacked one, immediately send one in-system notification to the newly assigned owner.
- Awaiting-acceptance notification confirmed: when a maintenance, repair, or rectification work order is submitted for foreman acceptance, immediately send one in-system notification to the foreman.
- Return notification confirmed: when the foreman returns a work order from awaiting acceptance to in progress, immediately send one in-system notification to the equipment owner that includes the required return reason.
- Closure notification confirmed: when the foreman accepts and closes a maintenance, repair, or rectification work order, immediately send one in-system notification to the equipment owner.
- Withdrawal notification confirmed: when maintenance staff withdraw a pending or in-progress work order, immediately send one in-system notification to the foreman that includes the required withdrawal reason.
- Preventive-maintenance upcoming-due reminders confirmed: send one in-system reminder to the equipment owner at these lead times—hourly 15 minutes, per shift 30 minutes, daily 2 hours, weekly 1 working day, bi-weekly 2 working days, monthly 3 working days, every two months 5 working days, quarterly 5 working days, semi-annually 10 working days, and annually 20 working days. Condition triggers notify immediately without a separate upcoming-due reminder; manufacturer-recommendation plans follow the matching calendar or condition rule. Working-day lead times use the official factory calendar.
- Preventive-maintenance overdue notification confirmed: when an incomplete order passes the due date plus 5 working days on the official factory calendar, immediately notify the equipment owner and foreman once; the equipment engineer can see the same overdue notification. Repeat weekly until maintenance execution is completed; pending foreman acceptance alone does not continue the overdue reminders.
- Preventive-maintenance execution content will use applicable `Responsible=Maintenance` rows in the source workbook's daily, weekly, monthly, and other checklists, using Task ID and Chinese task description; device-specific task applicability remains to be configured.
- Route workbook checklist rows by `Responsible`: `Operator` rows become operator inspections; `Maintenance` rows become maintenance work-order tasks. Follow the corresponding checklist cadence; configure equipment-specific applicability.
- Preventive-maintenance work orders can move to awaiting acceptance only after all applicable checklist actions for that equipment/frequency have been performed; otherwise they remain in progress.
- Maintenance staff must record the actual execution completion date and time before submitting a preventive-maintenance work order for acceptance; keep it separate from the foreman's acceptance timestamp and use it for metrics and recurrence.
- A performed checklist item with an abnormal result still counts as completed; require an exception description and create a linked rectification/repair work order. The original order may proceed to acceptance while the follow-up is tracked separately from valid failure events.
- Maintenance frequency types and all upcoming-due reminder defaults are approved. Calendar recurrences advance from actual maintenance execution completion, independent of acceptance time; non-working due dates move to the next factory working day. Calendar work orders generate on the due date; dual triggers generate once when either arrives first; only one open work order is allowed per equipment/task. The grace period is 5 factory working days. Actual factory calendar data, MES mapping, device-specific intervals/conditions, and checklist applicability must still be supplied.
- IT must confirm supported Python/Django/PostgreSQL versions, package source policy, and attachment security/storage limits before deployment.
- The supplied `TE_TPM_Database.xlsx` is source material, not an approved import. Its equipment sheet has 100 non-placeholder rows but only 70 distinct asset IDs (22 duplicated ID groups / 30 extra rows). The user confirmed each Asset ID uniquely identifies one asset and approved proceeding with those 70 as the provisional first-pilot candidate scope. Duplicate rows are conflicts for one asset, not additional devices. Several groups differ in description, serial number, model mark, or model; all criticality values are blank and `Department/Owner` contains only three department codes, not named maintenance owners. The initial ~80-device target may be revisited for later expansion.
- A provisional 80-row list that counted repeated Asset IDs is superseded and must not be imported as an 80-device pilot. The current 70-ID candidate is sorted numerically, with conflicting source groups flagged and no canonical values selected; user acceptance of the candidate scope does not approve direct import or unresolved asset fields.
- The workbook includes maintenance task/frequency catalogs but no confirmed per-asset plans or approved grace/notification/work-order rules. Its condition/process sheet has no operating-hour readings or MES mapping. Per user direction, leave MES interface/mapping blank until later input.

## Verification

- `uv sync --python 3.12`: PASS (Django 5.2.19 and psycopg 3.3.9 locked).
- `uv sync --extra equipment-register`: PASS (`openpyxl` 3.1.5, `segno` 1.6.6, and `defusedxml` 0.7.1 installed locally; production sourcing awaits IT).
- `DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 2`: PASS (32 tests: 29 asset-register and 3 health endpoint tests).
- `DEBUG=true uv run python manage.py check`: PASS (`System check identified no issues (0 silenced).`).
- `DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings`: PASS (`No changes detected`).
- Disposable local PostgreSQL 16.15 cluster on `127.0.0.1:55432`: all migrations applied; `env DEBUG=true ALLOWED_HOSTS=testserver,example.test,localhost DB_NAME=tpm_test DB_USER=tpm_test DB_PASSWORD= DB_HOST=127.0.0.1 DB_PORT=55432 uv run python manage.py test --settings=config.settings --verbosity 2`: PASS (32 tests). The temporary server was stopped after verification.
- Read-only source review of `TE_TPM_Database.xlsx`: 100 non-placeholder equipment rows, 70 distinct IDs, 22 duplicate ID groups, criticality blank on every row, and no individual maintenance-owner mapping. A 70-ID candidate list is sorted by numeric Asset ID; duplicate source rows and conflicting fields are flagged rather than chosen. No workbook content was imported or modified.
- Production settings check with all required database/host values and `ASSET_PUBLIC_ORIGIN=https://tpm.factory.example`: PASS; omitting `ASSET_PUBLIC_ORIGIN` is rejected at startup as intended.
- `./scripts/codex-check`: PASS (`codex-check: PASS`).
- Factory production PostgreSQL compatibility, networked deployment settings, and factory identity/TLS behavior remain unverified pending IT input; the local PostgreSQL verification used an isolated disposable cluster.
