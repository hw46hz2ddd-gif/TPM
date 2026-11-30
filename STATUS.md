# Project Status

Status: first implementation plan ready for review
Last updated: 2026-11-30

## Current baseline

- Cloned the user-selected public repository `hw46hz2ddd-gif/TPM` on branch `main`.
- The remote contains only `README.md` and `LICENSE`; no application stack, code, tests, or build commands are present.
- Added project context templates and copied the approved requirements and task backlog into this repository.
- GitHub connector reports read-only repository access; work is local and will not be pushed.
- Drafted a Django/PostgreSQL modular-monolith architecture proposal and completed an independent builder check.
- User approved the architecture design and confirmed the failure-date and attachment decisions.
- Drafted the first implementation plan for project skeleton and `/healthz/` liveness endpoint.
- Selected Python 3.12, Django 5.2 LTS, PostgreSQL 16, and uv as the local project baseline; production compatibility remains for IT confirmation.

## Next task

Create the Django project skeleton using the recorded runtime baseline, then implement and verify `/healthz/`.

## Blockers

- Factory IT must confirm production compatibility and dependency sourcing before deployment; the local development baseline is recorded in `docs/decisions/ADR-001-runtime-baseline.md`.
- MES interface details, risk scoring parameters, identity, notification timing, and operations targets remain open requirements; they are not needed for the initial shell.
- IT must confirm supported Python/Django/PostgreSQL versions, dependency policy, and attachment security/storage limits before affected implementation work.

## Verification

- Project structural check: PASS (`./scripts/codex-check`, 2026-11-30).
- Application checks: unavailable until the stack and first application slice are established.
