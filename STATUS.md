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
- MES interface details, risk scoring parameters, identity, notification timing, and operations targets remain open requirements; they are not needed for the initial shell.
- IT must confirm supported Python/Django/PostgreSQL versions, package source policy, and attachment security/storage limits before deployment.

## Verification

- `uv sync --python 3.12`: PASS (Django 5.2.19 and psycopg 3.3.9 locked).
- `uv sync --extra equipment-register`: PASS (`openpyxl` 3.1.5, `segno` 1.6.6, and `defusedxml` 0.7.1 installed locally; production sourcing awaits IT).
- `DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 2`: PASS (32 tests: 29 asset-register and 3 health endpoint tests).
- `DEBUG=true uv run python manage.py check`: PASS (`System check identified no issues (0 silenced).`).
- `DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings`: PASS (`No changes detected`).
- Production settings check with all required database/host values and `ASSET_PUBLIC_ORIGIN=https://tpm.factory.example`: PASS; omitting `ASSET_PUBLIC_ORIGIN` is rejected at startup as intended.
- `./scripts/codex-check`: PASS (`codex-check: PASS`).
- PostgreSQL migration consistency was not verified: the local server at `127.0.0.1:5432` refused a connection during the default dry-run check; the full migration/test run passed on in-memory SQLite.
