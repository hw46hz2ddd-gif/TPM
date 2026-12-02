# Task 5 Identity Input Package Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver a fillable, approvable factory identity input package and make it the single next-step reference for Task 5 identity decisions.

**Architecture:** Add one focused handoff document that collects identity-provider, directory, role-scope, authorization, lifecycle, and audit decisions without choosing them. Link it from the existing confirmation index and synchronize backlog and project status while keeping Task 5 and role authorization open.

**Tech Stack:** Markdown, repository document checks, `rg`, Git diff validation

**Spec:** `docs/superpowers/specs/2026-12-02-task-5-identity-input-package-design.md`

## Global Constraints

- Do not choose or imply a production identity provider, protocol, directory schema, role assignment, or audit-retention value.
- Do not request or store passwords, tokens, client secrets, private keys, or other secret material.
- Keep authentication and business authorization as separate decisions.
- Preserve the confirmed business responsibility baseline while marking the production action matrix as awaiting joint IT/business approval.
- Do not add or modify application code, database models, migrations, dependencies, pages, or APIs.
- Do not mark Task 5 or the Task 18 role-authorization slice complete.
- Preserve all existing user changes, including the pending backlog delivery-baseline corrections.

## Review Focus

- A respondent must be able to record that no factory SSO exists without the document silently selecting local passwords; Task 1 checks for an explicit “IT-approved alternative” decision field.
- A mutable username or display name must not be accepted as an immutable identifier without approval; Task 1 checks for a stable-identifier field and source evidence.
- One person holding multiple roles must not bypass unresolved separation-of-duties decisions; Task 1 checks for allowed combinations, prohibited combinations, and exception approval.
- Account disablement must preserve historical work-order references; Task 1 checks lifecycle and historical-reference requirements.
- Preparing the form must not be mistaken for receiving approval; Task 2 checks that backlog and status keep the approval item open.

---

### Task 1: Create the Factory Identity Input Request

**Files:**
- Create: `docs/handoffs/2026-12-02-task-5-identity-input-request.md`
- Reference: `docs/decisions/2026-12-01-work-order-business-rules.md`
- Reference: `docs/acceptance/2026-12-01-must-acceptance-matrix.md`

**Interfaces:**
- Consumes: the confirmed work-order responsibility baseline and the approved design constraints.
- Produces: a standalone Markdown input package whose section anchors can be linked from project status documents.

- [ ] **Step 1: Draft the identity-provider and directory-input sections**

Create sections for provider/protocol, provisioning or synchronization, environments, stable account identifier, directory fields, field sources, missing-field handling, and an IT-approved alternative when no factory identity service exists. Include a prominent instruction not to enter secrets.

- [ ] **Step 2: Draft the role, scope, and action-matrix sections**

Create fillable tables for the five roles, named people/accounts, factory/area/line/asset scope, approval owner, and effective date. Add the six actions—report, classify, withdraw, submit, return, close—with the confirmed business baseline shown separately from the production-approved role and scope fields.

- [ ] **Step 3: Draft multi-role and separation-of-duties decisions**

Add explicit fields for allowed and prohibited role combinations, report/classify and submit/close separation, delegation, emergency access, exception approver, expiry, and review evidence. Leave all factory-specific answers unselected.

- [ ] **Step 4: Draft lifecycle, security, and audit sections**

Cover joiner/mover/leaver ownership, disablement timing, synchronization failure, historical-reference preservation, network/session/password/MFA decisions, authorization change before/after values, requester/approver/operator, reason, source ticket, query access, retention, and review cadence.

- [ ] **Step 5: Add decision status and approval controls**

Define `待提供`, `待确认`, `已确认`, and `不适用` statuses. Add unresolved-item, responsible-owner, business-approver, IT-approver, approval-date, effective-date, and evidence/source fields. State that the package is complete only when every required item is approved or explicitly marked not applicable with a reason.

- [ ] **Step 6: Verify required content and forbidden content**

Run:

```bash
rg -n "不得填写.*密码|稳定.*标识|角色.*作用域|报告|分类|撤销|提交|退回|关闭|职责分离|历史.*保留|批准日期|生效日期" docs/handoffs/2026-12-02-task-5-identity-input-request.md
rg -n "password:|token:|client_secret|private_key" docs/handoffs/2026-12-02-task-5-identity-input-request.md
```

Expected: the first command finds every required concept; the second command returns no matches.

- [ ] **Step 7: Commit the standalone input package**

```bash
git add docs/handoffs/2026-12-02-task-5-identity-input-request.md
git commit -m "docs: add factory identity input request"
```

### Task 2: Link the Package and Synchronize Project Status

**Files:**
- Modify: `docs/handoffs/2026-12-01-remaining-confirmations.md:68-75`
- Modify: `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md:15-40`
- Modify: `STATUS.md:1-32`

**Interfaces:**
- Consumes: `docs/handoffs/2026-12-02-task-5-identity-input-request.md` from Task 1.
- Produces: one consistent project state: input package prepared, IT/business approval pending, role-authorization implementation not started.

- [ ] **Step 1: Link the dedicated package from I1**

Add a relative link under I1 in `2026-12-01-remaining-confirmations.md`. Keep all I1 input bullets open and state that the dedicated package is the required submission/approval format.

- [ ] **Step 2: Split the near-term backlog checkpoints**

Preserve the existing Task 18C delivery corrections. Mark “prepare the Task 5 identity input package” complete, add a separate unchecked item for obtaining IT/business approval, and keep the Task 18 role-authorization slice after that approval.

- [ ] **Step 3: Update project status without advancing implementation state**

Record that the package is ready and awaiting completed inputs and approval. Keep production identity mapping, role authorization, and the wider Task 5 parameters in blockers; set the next bounded task to obtaining the signed identity inputs.

- [ ] **Step 4: Verify status consistency**

Run:

```bash
rg -n "task-5-identity-input-request|身份输入.*已准备|等待.*确认|等待.*批准" docs/handoffs/2026-12-01-remaining-confirmations.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md STATUS.md
rg -n "任务 5.*已完成|角色授权.*已实现" docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md STATUS.md
```

Expected: the first command finds linked, pending-status language in all three files; the second command returns no matches.

- [ ] **Step 5: Run repository documentation gates**

Run:

```bash
./scripts/codex-check
git diff --check
git status --short
```

Expected: `codex-check: PASS`, no diff errors, and only the intended design, plan, handoff, confirmation, backlog, and status documents are changed.

- [ ] **Step 6: Commit synchronized project guidance**

```bash
git add STATUS.md docs/handoffs/2026-12-01-remaining-confirmations.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md docs/superpowers/specs/2026-12-02-task-5-identity-input-package-design.md docs/superpowers/plans/2026-12-02-task-5-identity-input-package.md
git commit -m "docs: prepare task 5 identity confirmation"
```

## Self-Review

- Spec coverage: both the standalone input package and the three required status links are assigned to tasks; non-goals remain explicit.
- Step scan: each step creates one document section, one status update, or one finite verification result.
- Type/interface consistency: Task 2 consumes the exact handoff path produced by Task 1.
- Review Focus: all five failure modes have explicit Task 1 or Task 2 checks.
- Proportion: the plan stays documentation-focused and does not prescribe application implementation.
