# TPM Equipment Maintenance System

On-premises responsive web/PWA for equipment records, risk review, preventive maintenance, inspections, repair work orders, and acceptance.

## Project state

The requirements, approved architecture, and implementation backlog are in `docs/superpowers/`. The project uses Python 3.12, Django 5.2 LTS, PostgreSQL 16, and `uv` as its local development baseline. Factory IT must confirm production compatibility and dependency sourcing before deployment; see [STATUS.md](STATUS.md) and [ADR-001](docs/decisions/ADR-001-runtime-baseline.md).

## Local development

Install Python 3.12 and `uv`, then install the locked dependencies:

```sh
uv sync --python 3.12 --extra equipment-register
```

The `equipment-register` extra enables local XLSX parsing and SVG QR generation. Factory IT must approve package sourcing and installation before production use.

For a local development run, set `DEBUG=true`. The development settings use a local-only secret key and default PostgreSQL connection values (`tpm_dev` at `127.0.0.1:5432`). Override them with `SECRET_KEY`, `ALLOWED_HOSTS`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, and `DB_PORT` as needed. Create the local database/user before running migrations. Local QR links use the current request origin; production must set `ASSET_PUBLIC_ORIGIN` to the canonical factory web origin (for example `https://tpm.factory.example`).

```sh
export DEBUG=true
uv run python manage.py check
uv run python manage.py migrate
uv run python manage.py runserver
```

Open `http://127.0.0.1:8000/assets/` for the register, or `/assets/import/` to download the XLSX template and import a workbook. Device profiles expose their SVG QR at `/assets/<uuid>/qr.svg`. Imports accept the documented Chinese headers or their English `snake_case` aliases; any invalid row blocks the entire batch and provides an anomaly CSV.

The complete local test suite uses an in-memory SQLite database:

```sh
env DEBUG=true uv run python manage.py test --settings=config.test_settings
```

Production deployment must configure the factory upload-size limit, dependency source, identity/roles/audit, `ASSET_PUBLIC_ORIGIN`, and trusted proxy/TLS host. These are not set by local defaults.

`runserver` is for local development only. Production requires an IT-supported WSGI/ASGI application server, production secrets and database environment variables, HTTPS termination, and the approved factory deployment configuration.

## Project guidance

- Read `AGENTS.md`, `CONTEXT.md`, and `STATUS.md` before project work.
- See `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md` for the implementation backlog.
- Run `./scripts/codex-check` to verify the project structure.
