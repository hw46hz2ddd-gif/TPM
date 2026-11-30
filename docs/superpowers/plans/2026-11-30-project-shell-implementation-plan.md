# TPM Project Shell Implementation Plan

> **For agentic workers:** Use `superpowers:executing-plans` to implement this plan task by task. Use checkbox syntax for tracking. Product behavior follows `superpowers:test-driven-development`.

**Goal:** Establish the first runnable Django project shell with a minimal liveness endpoint and documented local startup, creating the verified base for later equipment workflows.

**Architecture:** Use the user-approved Python/Django + PostgreSQL modular-monolith baseline. This first slice creates the Django package and a database-independent `/healthz/` endpoint; it does not implement equipment features or production deployment. Exact supported Python, Django, and PostgreSQL versions and dependency policy must be recorded from the factory IT standard before pinning dependencies.

**Tech Stack:** Python + Django; PostgreSQL for later business data. Exact versions and dependency manager are gated by Task 1.

**Spec:** `docs/superpowers/specs/2026-11-30-equipment-maintenance-architecture-design.md`; product requirements: `docs/superpowers/specs/2026-11-30-equipment-maintenance-system-design.md`.

## Global Constraints

- Single factory, approximately 200 devices; approximately 80 critical devices in the first pilot.
- Use one responsive web/PWA for desktop and mobile, deployed on an on-premises server and accessed over the factory network.
- Core workflows must not depend on external cloud services.
- Do not hard-code unapproved risk weights, grade thresholds, grace periods, notification timing, identity choices, backup targets, or MES freshness limits.
- The liveness endpoint must not depend on MES or the business database; it must not expose configuration, secrets, or internal diagnostics.
- The development server is for local development only; production must use a supported WSGI/ASGI application server and the IT-approved TLS/reverse-proxy setup.

## Review Focus

1. **Runtime differs from the factory-supported baseline:** Task 1 records and checks the installed Python/Django/PostgreSQL versions against the IT-approved values before dependency pins are added.
2. **Database or MES unavailable:** `/healthz/` remains a process-liveness signal and does not probe either dependency. Pin with `test_healthz_does_not_query_database` in Task 3; the core endpoint has no MES integration dependency.
3. **Secret/configuration leakage:** the response contains only the stable status payload. Pin with `test_healthz_returns_only_status_payload` in Task 3.
4. **Unsupported HTTP method:** health endpoint accepts GET only and returns 405 for POST. Pin with `test_healthz_rejects_post` in Task 3.
5. **Production deployment confusion:** local startup instructions clearly label Django's development server as development-only. Verify the README's startup and deployment notes in Task 2.

---

### Task 1: Record the factory runtime and dependency baseline

**Files:**
- Create: `docs/decisions/ADR-001-runtime-baseline.md`
- Modify: `CONTEXT.md`
- Modify: `STATUS.md`

**Interfaces:**
- Consumes: the approved architecture in `docs/superpowers/specs/2026-11-30-equipment-maintenance-architecture-design.md`.
- Produces: supported Python, Django, and PostgreSQL versions; package manager/dependency policy; and the local database/test setup consumed by Task 2.

- [x] **Step 1: Confirm the IT-supported runtime and package policy**

  Record the supported Python/Django/PostgreSQL versions, dependency manager, and whether local development may use a local PostgreSQL instance. If IT has no standard, record the selected compatible versions as a project decision and flag production compatibility for IT review.

- [x] **Step 2: Record the decision and update durable project context**

  Create `ADR-001-runtime-baseline.md` with the values, decision owner, and source. Update `CONTEXT.md` with exact versions, install command, database setup, and any remaining compatibility check. Update `STATUS.md` with Task 2 as next task.

- [x] **Step 3: Verify the recorded baseline**

  Run the approved version commands, for example `python --version`, `django-admin --version`, and `psql --version` where installed. Expected: actual values match the approved baseline or the ADR explicitly records that a local tool is not installed yet.

  Run: `./scripts/codex-check`
  Expected: `codex-check: PASS`.

- [x] **Step 4: Commit the decision record**

  ```bash
  git add docs/decisions/ADR-001-runtime-baseline.md CONTEXT.md STATUS.md
  git commit -m "docs: record application runtime baseline"
  ```

---

### Task 2: Create the Django project skeleton

**Files:**
- Create: `.gitignore`
- Create: `pyproject.toml`
- Create: `uv.lock`
- Create: `manage.py`
- Create: `config/__init__.py`
- Create: `config/settings.py`
- Create: `config/urls.py`
- Create: `config/wsgi.py`
- Create: `apps/__init__.py`
- Create: `apps/core/__init__.py`
- Create: `apps/core/apps.py`
- Create: `apps/core/tests/__init__.py`
- Modify: `CONTEXT.md`
- Modify: `README.md`
- Modify: `STATUS.md`

**Interfaces:**
- Consumes: exact runtime and package policy from Task 1.
- Produces: a runnable Django project with application settings sourced from environment variables, PostgreSQL configured as the business database, and an empty URL configuration ready for Task 3.

- [x] **Step 1: Add the project manifest and Django package layout**

  Use the dependency manager and exact supported versions recorded in Task 1. Set up the `config` project package and `apps` namespace, register `apps.core` in `INSTALLED_APPS`, and define `CoreConfig` in `apps/core/apps.py`. Do not add unapproved dependencies.

- [x] **Step 2: Configure environment-based settings**

  Read `SECRET_KEY`, `DEBUG`, allowed hosts, and PostgreSQL connection values from environment variables. Do not commit secrets. Keep development-only defaults clearly separated from production settings.

- [x] **Step 3: Verify Django configuration**

  Run: `python manage.py check`
  Expected: `System check identified no issues`.

- [x] **Step 4: Document local startup and update project status**

  Add the approved dependency install and environment setup commands to `README.md`. Document `python manage.py runserver` as local development only, not production deployment. Update `STATUS.md` with the actual check result and Task 3 as next task.

- [x] **Step 5: Commit the runnable skeleton**

  ```bash
  git add pyproject.toml manage.py config apps README.md STATUS.md
  git commit -m "chore: scaffold Django application"
  ```

---

### Task 3: Add the minimal liveness endpoint

**Files:**
- Create: `apps/core/views.py`
- Create: `apps/core/tests/test_health.py`
- Modify: `config/urls.py`
- Modify: `STATUS.md`

**Interfaces:**
- Consumes: Django project skeleton from Task 2.
- Produces: `apps.core.views.healthz(request: HttpRequest) -> JsonResponse`, mounted at `GET /healthz/`, returning HTTP 200 and exactly `{"status":"ok"}` without querying PostgreSQL or calling MES.

- [x] **Step 1: Write the failing behavior tests**

  In `apps/core/tests/test_health.py`, define:
  - `test_healthz_returns_only_status_payload`: GET `/healthz/` returns status 200, JSON `{"status": "ok"}`, and JSON content type.
  - `test_healthz_does_not_query_database`: the endpoint is tested with Django `SimpleTestCase` and performs no database access.
  - `test_healthz_rejects_post`: POST `/healthz/` returns 405.

- [x] **Step 2: Run the focused tests and confirm the expected failure**

  Run: `python manage.py test apps.core.tests.test_health --verbosity 2`
  Expected: FAIL because `/healthz/` returns 404; no import or settings error.

- [x] **Step 3: Implement the minimal health view and route**

  Implement `healthz` in `apps/core/views.py`. Restrict it to GET, return only the JSON status payload, and mount `/healthz/` in `config/urls.py`. Keep the view independent of database and MES modules.

- [x] **Step 4: Run focused and full checks**

  Run: `python manage.py test apps.core.tests.test_health --verbosity 2`
  Expected: all three health tests PASS.

  Run: `python manage.py test --verbosity 2`
  Expected: full Django suite PASS.

  Run: `./scripts/codex-check`
  Expected: `codex-check: PASS`.

- [x] **Step 5: Update status and commit the endpoint**

  Record the endpoint, exact verification commands/results, and the next backlog slice in `STATUS.md`.

  ```bash
  git add apps/core/views.py apps/core/tests/test_health.py config/urls.py STATUS.md
  git commit -m "feat: add application liveness endpoint"
  ```

---

## Next Plan Boundary

After the shell is runnable, create a separate implementation plan for the first user-facing equipment-register slice: asset model, Excel import anomaly report, search, and QR routing. Plan maintenance planning/MES triggers, inspections/work orders, reporting, and production operations as independently reviewable slices tied to the project backlog.

## Self-Review

- **Spec coverage:** This bounded plan covers project bootstrap and liveness only. Equipment/workflow requirements remain in the project backlog and will be planned as later slices.
- **Step scan:** Each step names a concrete artifact, command, behavior, or expected result. The test command is run only after Task 2 has created the Django test harness, so the expected red result is a 404 rather than a missing-project error.
- **Type consistency:** The Task 3 view signature and URL path are defined once and used by its tests.
- **Review Focus:** All five bootstrap risks have an owning Task 1, Task 2, or Task 3 verification.
- **Proportion:** This plan is scoped to the first runnable slice and avoids duplicating the 25-item project backlog.
