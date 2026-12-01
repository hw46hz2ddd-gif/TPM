# Project Context

## Purpose

Provide a factory-maintained equipment system that connects the equipment register, risk review, preventive maintenance plans, operator inspections, repair work orders, and foreman acceptance.

## Scope

### In scope

- One factory, approximately 200 assets; first pilot approximately 80 critical assets.
- Responsive web/PWA used on desktop and phones, deployed on the factory network.
- Excel asset import, QR/search, configurable risk scoring, maintenance templates and triggers, MES runtime readings, inspection and repair workflows, in-app notifications, dashboards, exports, role permissions, audit, and backup/recovery readiness.

### Out of scope

- Multi-factory management, a native mobile application, spare-parts inventory/procurement, predictive maintenance, and automatic production-window scheduling.
- A promised failure-reduction percentage before a reliable system baseline exists.

## Technical shape

- Language/runtime: Python 3.12 + Django 5.2 LTS modular monolith, selected as the local project baseline; production support compatibility remains subject to IT review.
- Database: PostgreSQL 16 baseline; production server version must be confirmed by IT.
- Main entry points: `config/urls.py` routes `/healthz/` and `apps.assets.urls`; the initial equipment register lives in `apps.assets`, while the reusable core work-order state service lives in `apps.workorders` without a page/API entry point yet.
- Deployment: On-premises server and factory network; core workflows must not depend on external cloud services.
- Dependency manager: `uv` with `pyproject.toml` and `uv.lock`; factory package sourcing/install policy remains subject to IT review.
- Local base install: `uv sync --python 3.12`; enable the local register/import/QR extras with `uv sync --python 3.12 --extra equipment-register`. Dependency versions are recorded in `uv.lock`; production sourcing remains subject to IT approval.
- Local database: PostgreSQL 16 is configured through `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, and `DB_PORT`. In local `DEBUG=true` mode the defaults target a developer-created `tpm_dev` database on `127.0.0.1:5432`; production mode requires all five values explicitly.
- Public QR origin: production mode requires `ASSET_PUBLIC_ORIGIN` with the canonical HTTP(S) scheme and factory hostname (plus an optional port); local debug mode can use the current request origin.
- Verification commands: `./scripts/codex-check` for project structure, `DEBUG=true uv run python manage.py check` for Django configuration, and `DEBUG=true uv run python manage.py test --settings=config.test_settings` for the full suite using in-memory SQLite.

## Domain vocabulary

- **Equipment owner:** The named maintenance person who receives that asset's work orders directly.
- **Preventive maintenance:** Planned maintenance triggered by a calendar schedule, MES runtime threshold, or either condition when dual-triggered.
- **Inspection rectification:** A corrective work item raised by an inspection finding and handled separately from a failure event when production has not stopped.
- **Failure event:** An equipment function failure or performance degradation requiring maintenance intervention; production stoppage is not required. Planned maintenance and inspection rectification are separate and excluded. Duplicate reports merge into one event. False or withdrawn reports do not count. Exclusion reasons are duplicate (linked to primary work order), no fault reproduced/equipment normal, data entry error, reporter withdrew, request canceled, or other with a required note; maintenance selects, foreman reviews.
- **Work-order classification:** Operators submit observed symptoms and timestamps; maintenance staff assign the final event type; the foreman reviews the classification and required fields before closure.
- **Unplanned downtime:** Production recovery time minus the recorded stop time for a failure that stopped production.
- **Execution completion:** The time maintenance staff finish work; this drives preventive-maintenance completion metrics.
- **Foreman acceptance:** A separate review/close decision after execution completion.

## Durable decisions

- The selected delivery route is a custom responsive web/PWA hosted on the factory network.
- Calendar plans advance from the actual maintenance execution completion date plus the configured interval; early or late completion shifts the next due date. If the calculated date is a non-working day in the official factory calendar, move it to the next working day. Foreman acceptance is recorded separately and does not anchor recurrence.
- For dual-trigger maintenance, whichever trigger occurs first creates one work order. There may be at most one open work order per asset and maintenance task.
- Risk score changes request plan review; they do not silently change an approved maintenance interval.
- Python 3.12 + Django 5.2 LTS + PostgreSQL 16 is the approved project development baseline. Confirm production versions and dependency policy with IT before deployment.
- Equipment codes are displayed with their entered casing and made unique using a trimmed Unicode `casefold()` key; public profile routes use stable UUIDs.
- The user confirmed that source `Asset ID` is the unique asset identifier. Repeated `Asset ID` rows are data conflicts for one asset, not additional assets; do not count them as separate pilot devices or choose conflicting row values automatically.
- The source workbook contains 70 unique `Asset ID` values. The user approved proceeding with these 70 as the provisional first-pilot candidate scope; this approves the candidate count/list only, not conflicted asset fields, owners, criticality, or direct import. The initial ~80-device target can be revisited for later expansion.
- The user approved the risk factor sets: likelihood uses commissioning year, runtime/cycle counts, and available failure/maintenance history; consequence uses downtime impact, substitutability, repair difficulty/recovery time, safety, environmental, quality, and regulatory impact. Each factor uses an integer 1–5 scale (1 very low, 5 very high). Commissioning age is scored at the assessment date: ≤5 years=1, >5–10=2, >10–15=3, >15–20=4, >20=5. Provisional likelihood and consequence scores are separate arithmetic means of entered factors; missing factors are excluded from the denominator, explicitly listed with completion counts, and never treated as low scores. If any required factor is missing, hide the combined score and formal grade. With complete factors, the combined score is 50% likelihood plus 50% consequence. Formal grades are low [1,2), medium [2,3), high [3,4), and very high [4,5]. Risk scores are reviewed every 12 months. A valid failure requiring downtime or major repair, a safety/environmental/quality/regulatory incident, or a material change in equipment configuration, process load, or backup capacity triggers an early-review reminder for equipment-engineer reassessment; the system does not change scores or approved maintenance intervals automatically. Only the equipment-engineer role may configure scoring factors, weights, or grade thresholds; IT admins are read-only by default, with changes audited including before/after values, actor, time, and reason. Runtime/cycle factors remain missing until MES data is available. All other factor anchors are confirmed, including safety, environmental, quality, and regulatory scales subject to current factory EHS/QMS/compliance standards; pilot calibration and final rule approval remain open.
- The user approved the workbook's maintenance frequency types for initial system support: hourly, per shift, daily, weekly, bi-weekly, monthly, bi-monthly, quarterly, semi-annually, annually, condition-based, and manufacturer's recommendation. “Bi-Monthly” means once every two months. This approves the available types only; per-equipment interval values and condition triggers still require configuration.
- The user confirmed calendar maintenance recurrences advance from the actual maintenance execution completion date; early or late completion shifts the next due date accordingly. The foreman's acceptance time remains a separate timestamp and is not the recurrence anchor.
- If the computed calendar due date falls on a non-working day in the official factory calendar, move it to the next working day. The recurrence anchor remains actual maintenance execution completion time.
- Generate a calendar-based preventive-maintenance work order on its due date, with no advance pre-generation. A runtime threshold trigger generates when its approved threshold is reached.
- For the same equipment and maintenance task, allow at most one open work order. Suppress another while one remains open; after it closes, create one new work order if the next due date has already arrived.
- The user approved the work-order state set and flow: system-created orders start as pending; maintenance staff move them from pending to in progress and then awaiting acceptance; the foreman closes an order or returns it to in progress, with a required return reason; maintenance staff may withdraw an order from pending or in progress with a reason. Closed and withdrawn are terminal states; later work requires a new order.
- The local `apps.workorders` core implements maintenance, repair, and rectification order types; the approved state edges; required return/withdrawal reasons; separate execution-completion and acceptance fields; protected actor references; database constraints; locked transactional transitions with a required optimistic `state_version`; and append-only state events. Role authorization, notifications, repair-specific fields, activity-order uniqueness, pages/APIs, and real identity mapping remain separate tasks.
- Repair work orders have a one-to-one `RepairDetails` record with explicit occurrence, production-stop, cause, and equipment-restoration states; database-constrained time combinations; a concurrency-safe `details_version`; and locked submission/closure guards. Incomplete records may remain in progress, not-restored repairs may be submitted for foreman review but cannot close, and an explicitly pending cause analysis does not block closure after restoration. The follow-up workflow itself remains separate.
- For failure work orders, discovery time is required; occurrence time may be marked unknown when it cannot be determined. If production stopped, both stop time and production-recovery time are required, and recovery cannot precede the stop. If production did not stop, both downtime fields remain blank.
- Before submitting a failure-repair work order for acceptance, maintenance staff must record the repair actions and treatment result. The failure cause cannot be blank; when unresolved, explicitly select “未查明/待分析”. If the equipment has returned to normal and all required repair records are complete, the foreman may close the work order while cause analysis continues as a traceable follow-up. The closed work order remains a valid failure event when it otherwise meets the confirmed definition.
- For an unresolved-cause follow-up, the original maintenance worker performs the cause analysis, the equipment engineer reviews the conclusion, and the foreman closes the follow-up. The target is completion within 10 working days after the original work order closes, calculated with the official factory calendar. This is a non-blocking target: passing it marks the follow-up past target and keeps it open, without reopening or invalidating the closed work order.
- After an unresolved-cause follow-up passes its 10-working-day target, send an in-system reminder once per week to the original maintenance worker and equipment engineer; the foreman can see the same reminder/status. Stop reminders when the follow-up closes.
- When a maintenance, repair, or rectification work order is created, immediately send one in-system notification to the equipment owner.
- If an equipment owner is missing when a work order is created, keep the order in the pending queue and immediately send an in-system notification to the foreman and equipment engineer.
- When a pending work order that lacked an owner is later assigned, immediately send one in-system notification to the newly assigned owner.
- When a maintenance, repair, or rectification work order is submitted for foreman acceptance, immediately send one in-system notification to the foreman.
- When the foreman returns a work order from awaiting acceptance to in progress, immediately send one in-system notification to the equipment owner and include the required return reason.
- When the foreman accepts and closes a maintenance, repair, or rectification work order, immediately send one in-system notification to the equipment owner.
- When maintenance staff withdraw a pending or in-progress work order, immediately send one in-system notification to the foreman and include the required withdrawal reason.
- Before a preventive-maintenance plan reaches its due date, send one in-system upcoming-due reminder to the equipment owner. Approved lead times are: hourly 15 minutes; per shift 30 minutes; daily 2 hours; weekly 1 working day; bi-weekly 2 working days; monthly 3 working days; every two months 5 working days; quarterly 5 working days; semi-annually 10 working days; and annually 20 working days. Working-day lead times use the official factory calendar.
- Condition-triggered plans have no separate upcoming-due reminder; generate the work order and notify its owner immediately when the condition triggers. Manufacturer-recommendation plans use the matching calendar-frequency lead time, or immediate notification when configured as a condition trigger.
- When a preventive-maintenance work order remains incomplete as it passes the due-date-plus-5-working-day grace boundary, immediately send one overdue in-system notification to the equipment owner and foreman; the equipment engineer can see the same overdue status/notification.
- While that preventive-maintenance work order remains execution-incomplete, repeat the overdue notification once per week to the equipment owner and foreman, visible to the equipment engineer. Stop the repeat reminders when maintenance execution is completed, even if foreman acceptance is still pending.
- For preventive-maintenance execution content, use applicable `Responsible=Maintenance` rows from the workbook's `Checklist - Daily`, `Checklist - Weekly`, `Checklist - Monthly`, and `Checklist - Other` sheets as checkboxes. Each row is identified by Task ID and Chinese task description; device-specific task applicability still requires configuration.
- Use each workbook checklist row's `Responsible` value to route it: `Operator` items become operator inspection tasks and `Maintenance` items become maintenance work-order tasks. Use the cadence of the corresponding daily, weekly, monthly, or other checklist; equipment-specific applicability remains to be configured.
- A preventive-maintenance work order may be submitted for foreman acceptance only after every checklist item applicable to that equipment and frequency has been performed. If any applicable item remains unperformed, the order stays in progress.
- Before submitting a preventive-maintenance work order for acceptance, maintenance staff must record the actual execution completion date and time. Store it separately from the foreman's acceptance timestamp; use it for completion metrics and recurrence calculation.
- If an inspection/checklist item was performed but reveals an abnormality, record the inspection as completed with an abnormal result, require an exception description, and create a linked rectification/repair work order. The original inspection/maintenance order may proceed to acceptance; track the follow-up rectification separately from valid failure events.
- The user confirmed dual-trigger preventive maintenance behavior: when a plan has both a calendar schedule and an MES runtime threshold, whichever is reached first generates one work order; simultaneous triggers still produce only one. MES interface/mapping details remain deferred.
- The user set the initial pilot's preventive-maintenance grace period to a uniform 5 working days and confirmed the factory's official work calendar (including weekend shifts, holidays, and make-up workdays) as the source. Completion status is evaluated from maintenance execution completion time against the due date plus five working days; foreman acceptance remains separate. The actual calendar data must be provided before this can be calculated reliably; do not substitute a Monday–Friday calendar.
- Historical failure and maintenance records use a rolling 12-month lookback from the assessment date; missing or incomplete history remains missing and is not treated as zero failures.
- For complete records in that window, valid unplanned failure counts map to scores as 0=1, 1=2, 2=3, 3=4, and 4+=5. Scheduled maintenance and inspection rectification are not failures; final valid-failure classification follows task 4.
- Downtime impact is scored separately from duration by production scope: 1=no output impact, 2=single machine affected but backup/bypass maintains output, 3=operation/cell reduced output, 4=production line stopped, 5=multiple lines or factory-wide impact.
- Downtime duration uses the longest stop-to-production-recovery interval among valid failures in the rolling 12 months before assessment; no valid stoppage or incomplete start/recovery timestamps remains missing, not zero hours. Valid-failure definition follows task 4.
- Duration anchors: ≤1h=1, >1–4h=2, >4–8h=3, >8–24h=4, >24h=5.
- Substitutability anchors (separate from production-scope impact): 1=equivalent automatic redundancy, 2=equivalent manual standby changeover, 3=alternate route with partial output, 4=temporary workaround with significant capacity/time constraints, 5=no substitute until repair.
- Repair-difficulty anchors (excluding repair duration): 1=routine in-house repair with standard tools/spares, 2=in-house specialist with stocked spares, 3=special skills/tools but in-house completion, 4=OEM/vendor onsite or non-stock spares, 5=major rebuild/offsite overhaul or no mature repair method.
- Safety-impact anchors: 1=no credible safety impact, 2=near miss/first aid only with no work restriction, 3=medical treatment or temporary work restriction, 4=potential serious injury/permanent disability, 5=potential fatality or multiple serious injuries. Use the current factory EHS severity standard if it differs.
- Environmental-impact anchors: 1=no impact, 2=minor fully contained onsite release, 3=reportable but contained onsite event, 4=limited offsite impact or permit exceedance requiring authority response, 5=major/persistent offsite pollution or broad ecological/community impact. Use the current factory environmental/EHS standard if it differs.
- Quality-impact anchors: 1=no impact, 2=isolated product caught/corrected onsite without lot/shipment effect, 3=lot hold/rework/scrap caught before shipment, 4=nonconforming product reaches customer requiring notification/return/field action, 5=systemic escape across customers/lots requiring recall. Use the current factory QMS standard if it differs.
- The equipment XLSX importer accepts only `.xlsx`, reads the first sheet without evaluating formulas, uses `defusedxml`, and writes no assets if any row or header has an issue. Failed/successful import summaries and issue rows are retained in PostgreSQL.
- QR links use `ASSET_PUBLIC_ORIGIN` in production so incoming Host headers or ports cannot change the printed destination; debug mode uses the request origin for local development.
- The local equipment register and import/QR extras are not production-ready until IT sets the upload-size limit, approves package sourcing, and the project completes authentication, authorization, audit, and proxy/TLS configuration.
- MES interface details and runtime-risk anchors, final pilot score calibration, per-equipment plan/checklist applicability, identity, attachment limits, and operational targets still require actual source data or IT parameters before implementation can depend on them.
- The user explicitly deferred MES interface and device-mapping details until later. Keep that integration unconfigured and do not infer a source contract or substitute values.

## Source of truth

- Product requirements: `docs/superpowers/specs/2026-11-30-equipment-maintenance-system-design.md`
- Equipment-register slice design: `docs/superpowers/specs/2026-12-01-equipment-register-design.md`
- Equipment-register implementation plan: `docs/superpowers/plans/2026-12-01-equipment-register.md`
- Work-order core design: `docs/superpowers/specs/2026-12-01-work-order-core-design.md`
- Work-order core implementation plan: `docs/superpowers/plans/2026-12-01-work-order-core.md`
- Repair work-order details design: `docs/superpowers/specs/2026-12-02-repair-work-order-details-design.md`
- Repair work-order details implementation plan: `docs/superpowers/plans/2026-12-02-repair-work-order-details.md`
- Task backlog: `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`
