# ADR-001: Runtime and dependency baseline

- **Status:** Project development baseline selected; factory production compatibility pending IT review.
- **Date:** 2026-11-30
- **Decision owner:** Codex, following the user-approved architecture and implementation plan.

## Context

The GitHub repository had no application code or runtime standard. The product requirements assign exact framework, database, and deployment versions to the factory development and IT teams, but no such standard was present in the repository or task context. The user approved Django + PostgreSQL as the architecture baseline and selected Native execution.

The local environment provides a Python 3.12.14 runtime, `uv` 0.13.1, and PostgreSQL client 16.15. The default macOS `python3` is 3.9.6, and Django is not installed in either the default Python environment or the selected runtime yet.

## Decision

- Target Python 3.12 for development and deployment compatibility review. The repository will declare the supported Python range in `pyproject.toml`; the local 3.12.14 runtime will be used for this implementation.
- Use Django 5.2 LTS, constrained to the 5.2 patch series and locked to an exact patch version in `uv.lock`. Django 5.2 supports Python 3.12 and PostgreSQL 14 or newer; its security support is scheduled through April 2028.
- Use PostgreSQL 16 as the local and initial target baseline. The local client is 16.15. IT must confirm the factory server version before production deployment.
- Use `uv` with `pyproject.toml` and `uv.lock` for local dependency management. The local `uv` version is 0.13.1; the factory installation method remains subject to IT policy.
- Permit local development against a local PostgreSQL instance. The first liveness endpoint remains database-independent and does not require the service to be running.

## Rationale

Django 5.2 is an LTS release and supports the available Python 3.12 runtime and the local PostgreSQL 16 baseline. Selecting the LTS branch gives this on-premises system a longer security-maintenance window than the current feature release. `uv` is already available in the development environment and produces a lockfile for reproducible installs.

## Consequences and open checks

- The system Python 3.9.6 is not used for this project. Developers need Python 3.12 or a compatible factory-supported version.
- The actual Django patch version will be fixed by the committed lockfile when dependencies are installed.
- IT must confirm Python/Django/PostgreSQL versions, dependency sourcing, and production installation policy before deployment. If the factory standard conflicts, record a replacement ADR before production dependencies or deployment configuration are changed.
- No production credentials or database secrets belong in the repository.

## References

- [Django 5.2 release notes: LTS status and Python compatibility](https://docs.djangoproject.com/en/5.2/releases/5.2/)
- [Django 5.2 release notes: PostgreSQL 14+ support](https://docs.djangoproject.com/en/5.2/releases/5.2/)
- [Django release roadmap: Django 5.2 support through April 2028](https://docs.djangoproject.com/en/dev/releases/6.2/)
