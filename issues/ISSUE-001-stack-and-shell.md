# ISSUE-001: Confirm stack and bootstrap the application shell

## Goal

Establish the factory-approved application stack and create a runnable on-premises responsive web/PWA shell that can host later equipment-management workflows.

## In scope

- Confirm the factory's existing language/runtime, framework, database, authentication, dependency, deployment, and logging standards with the development/IT owners.
- Record the selected stack and constraints in `CONTEXT.md`.
- Add the smallest runnable application shell, local development instructions, a health/readiness endpoint, and an initial test/build command based on the selected stack.

## Out of scope

- Equipment CRUD, MES integration, risk calculations, work orders, authentication integration, production deployment, and unapproved dependencies.

## Completion criteria

- The chosen stack matches a recorded factory standard or an explicit project decision.
- A developer can start the application using documented commands.
- A health/readiness check returns success when the application is available.
- The initial automated check demonstrates the health behavior and passes with the repository's documented verification command.
- `CONTEXT.md` and `STATUS.md` record the decision, commands, result, and next task.

## Verification

- Run the selected stack's documented test/build command and a local health-check smoke test.
- Run `./scripts/codex-check` after updating project context/status.

## Blocking edges

- The requirements assign stack and deployment technology selection to the factory development/IT teams; no such standard is present in the repository yet.

## Notes

- Source requirements: `docs/superpowers/specs/2026-11-30-equipment-maintenance-system-design.md`, sections 3, 8, 12, and 13.
- Follow TDD for application behavior after the stack is confirmed.
