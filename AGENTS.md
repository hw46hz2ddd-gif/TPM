# Project Instructions

Global Codex working agreements apply first. Read `CONTEXT.md` before architectural or domain changes and `STATUS.md` before resuming work.

## Product boundaries

- Build a single-factory, on-premises responsive web/PWA for approximately 200 devices, starting with an approximately 80-device pilot.
- Do not add multi-factory support, a native mobile app, spare-parts inventory, predictive maintenance, or cloud-dependent core flows without a scope change.
- Do not hard-code unapproved risk weights, grade thresholds, grace periods, notification timings, identity choices, backup targets, or MES freshness limits.
- Preserve the distinction between equipment failure and inspection rectification, maintenance execution completion and foreman acceptance, and failure occurrence time and production downtime.

## Implementation workflow

- Keep each implementation slice bounded and update `STATUS.md` when its next task or blockers change.
- Use test-driven development for product behavior: write a failing test, verify the failure, implement the smallest change, then run the relevant suite.
- The user-approved architecture baseline is Python/Django + PostgreSQL. Before pinning exact versions or adding production dependencies, confirm the factory development/IT support matrix and record it in `CONTEXT.md`.
- Preserve remote history. The current GitHub connection is read-only; do not attempt to push.

## Verification

- Run `./scripts/codex-check` after changing project guidance or status files.
- Use only test, lint, type-check, build, and smoke-test commands that exist in the repository after the stack is selected.
- Report exact verification results and remaining risks before claiming completion.
