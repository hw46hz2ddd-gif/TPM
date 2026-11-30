# TPM Equipment Maintenance System

On-premises responsive web/PWA for equipment records, risk review, preventive maintenance, inspections, repair work orders, and acceptance.

## Project state

The requirements, approved architecture, and implementation backlog are in `docs/superpowers/`. The project uses Python 3.12, Django 5.2 LTS, PostgreSQL 16, and `uv` as its local development baseline. Factory IT must confirm production compatibility and dependency sourcing before deployment; see [STATUS.md](STATUS.md) and [ADR-001](docs/decisions/ADR-001-runtime-baseline.md).

## Local development

Install Python 3.12 and `uv`, then install the locked dependencies:

```sh
uv sync --python 3.12
```

For a local development run, set `DEBUG=true`. The development settings use a local-only secret key and default PostgreSQL connection values (`tpm_dev` at `127.0.0.1:5432`). Override them with `SECRET_KEY`, `ALLOWED_HOSTS`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, and `DB_PORT` as needed. Create the local database/user before running migrations.

```sh
export DEBUG=true
uv run python manage.py check
uv run python manage.py migrate
uv run python manage.py runserver
```

`runserver` is for local development only. Production requires an IT-supported WSGI/ASGI application server, production secrets and database environment variables, HTTPS termination, and the approved factory deployment configuration.

## Project guidance

- Read `AGENTS.md`, `CONTEXT.md`, and `STATUS.md` before project work.
- See `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md` for the implementation backlog.
- Run `./scripts/codex-check` to verify the project structure.
