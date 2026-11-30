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
- Main entry points: `config/urls.py` routes `/healthz/` and `apps.assets.urls`; the initial equipment register lives in `apps.assets`.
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
- **Failure event:** A maintenance-confirmed equipment failure; a failure can count even when production did not stop.
- **Unplanned downtime:** Production recovery time minus the recorded stop time for a failure that stopped production.
- **Execution completion:** The time maintenance staff finish work; this drives preventive-maintenance completion metrics.
- **Foreman acceptance:** A separate review/close decision after execution completion.

## Durable decisions

- The selected delivery route is a custom responsive web/PWA hosted on the factory network.
- Calendar plans advance on fixed planned dates and do not drift based on actual completion dates.
- For dual-trigger maintenance, whichever trigger occurs first creates one work order. There may be at most one open work order per asset and maintenance task.
- Risk score changes request plan review; they do not silently change an approved maintenance interval.
- Python 3.12 + Django 5.2 LTS + PostgreSQL 16 is the approved project development baseline. Confirm production versions and dependency policy with IT before deployment.
- Equipment codes are displayed with their entered casing and made unique using a trimmed Unicode `casefold()` key; public profile routes use stable UUIDs.
- The equipment XLSX importer accepts only `.xlsx`, reads the first sheet without evaluating formulas, uses `defusedxml`, and writes no assets if any row or header has an issue. Failed/successful import summaries and issue rows are retained in PostgreSQL.
- QR links use `ASSET_PUBLIC_ORIGIN` in production so incoming Host headers or ports cannot change the printed destination; debug mode uses the request origin for local development.
- The local equipment register and import/QR extras are not production-ready until IT sets the upload-size limit, approves package sourcing, and the project completes authentication, authorization, audit, and proxy/TLS configuration.
- MES interface details, risk scoring parameters, identity, notification cadence, attachment limits, and operational targets remain undecided and must be confirmed before implementation depends on them.

## Source of truth

- Product requirements: `docs/superpowers/specs/2026-11-30-equipment-maintenance-system-design.md`
- Equipment-register slice design: `docs/superpowers/specs/2026-12-01-equipment-register-design.md`
- Equipment-register implementation plan: `docs/superpowers/plans/2026-12-01-equipment-register.md`
- Task backlog: `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`
