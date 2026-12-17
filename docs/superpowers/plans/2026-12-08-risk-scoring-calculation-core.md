# Task 11 Risk Scoring Calculation Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a configuration-driven, pure-Python risk-scoring core that reports provisional dimension scores and missing inputs, and emits a combined score and formal grade only when all required factors are present.

**Architecture:** Add an `apps.risk` domain package that has no Django models, ORM imports, or `INSTALLED_APPS` entry. Immutable value objects carry explicit factor definitions, values, weights, and grade bands into pure calculation functions; future persistence and UI layers will adapt approved configuration and equipment data to this interface.

**Tech Stack:** Python 3.12 standard library (`dataclasses`, `decimal`, `unittest`), Django 5.2 test runner for repository integration.

**Spec:** `docs/superpowers/specs/2026-12-08-risk-scoring-calculation-core-design.md`

## Global Constraints

- Factor values are non-boolean integers from 1 through 5; `None` is the only missing-value representation.
- Missing factors are excluded from dimension averages and are never converted to zero, one, or another low-risk default.
- Any missing required factor suppresses the combined score and formal grade.
- Weights, factor sets, and grade bands are explicit inputs; the service must not select or publish a production rule version.
- Arithmetic uses `Decimal`; the domain service does not quantize or format scores before grade matching.
- This slice adds no models, migrations, pages, forms, APIs, permissions, audit records, MES reads, historical-data queries, reminders, or maintenance-plan mutations.
- Task 11 remains partially complete after this plan; pilot calibration and final production-rule approval remain open.

## Review Focus

- Python `bool` is an `int` subclass: `True` and `False` must be rejected instead of scoring as 1 or 0; Task 1 pins this behavior.
- A duplicate, omitted, or unknown factor key can corrupt completion counts: malformed definition/value key sets must fail rather than be normalized silently; Task 1 pins this behavior.
- A dimension may contain only missing values: it must return `score=None`, correct counts, and prevent a combined score; Tasks 1 and 2 pin this behavior.
- Decimal weights may look valid after float-style rounding but not total exactly one: weight validation must use the supplied `Decimal` values and reject any non-exact total; Task 2 pins this behavior.
- Grade bands can overlap, contain gaps, or mishandle exactly 5: validation must require continuous `[1,5]` coverage with only the final upper bound inclusive; Task 2 pins this behavior.

---

### Task 1: Immutable Dimension Inputs and Provisional Scores

**Files:**
- Create: `apps/risk/__init__.py`
- Create: `apps/risk/scoring.py`
- Create: `apps/risk/tests/__init__.py`
- Create: `apps/risk/tests/test_scoring.py`

**Interfaces:**
- Consumes: only Python standard-library types.
- Produces: `InvalidRiskScoringInput`, `FactorDefinition`, `FactorValue`, `RiskDimensionInput`, `RiskDimensionScore`, and `score_dimension(dimension: RiskDimensionInput) -> RiskDimensionScore` for Task 2.

- [ ] **Step 1: Write failing tests for provisional scores and missing-data output**

Add `RiskDimensionScoringTests` using `unittest.TestCase` with these exact behaviors:

```python
def test_scores_only_entered_factors_and_reports_missing(self):
    result = score_dimension(
        RiskDimensionInput(
            key="likelihood",
            factor_definitions=(
                FactorDefinition("age", required=True),
                FactorDefinition("runtime", required=True),
                FactorDefinition("history", required=False),
            ),
            factor_values=(
                FactorValue("age", 2),
                FactorValue("runtime", None),
                FactorValue("history", 4),
            ),
            weight=Decimal("0.5"),
        )
    )
    self.assertEqual(result.score, Decimal("3"))
    self.assertEqual(result.completed_count, 2)
    self.assertEqual(result.total_count, 3)
    self.assertEqual(result.missing_factor_keys, ("runtime",))
    self.assertEqual(result.missing_required_factor_keys, ("runtime",))
```

Also add tests asserting that:

- all values `None` produce `score is None`, zero completed, and all keys missing in definition order;
- an optional missing factor is reported but does not enter `missing_required_factor_keys`;
- input tuples and output objects are frozen dataclasses.

- [ ] **Step 2: Run the focused tests and verify the expected import failure**

Run:

```bash
DEBUG=true uv run python manage.py test apps.risk.tests.test_scoring.RiskDimensionScoringTests --settings=config.test_settings --verbosity 2
```

Expected: FAIL because `apps.risk.scoring` does not exist.

- [ ] **Step 3: Implement the immutable dimension types and minimal scoring function**

In `apps/risk/scoring.py`, add these frozen dataclasses and signature:

```python
class InvalidRiskScoringInput(ValueError): ...

@dataclass(frozen=True)
class FactorDefinition:
    key: str
    required: bool = True

@dataclass(frozen=True)
class FactorValue:
    key: str
    value: int | None

@dataclass(frozen=True)
class RiskDimensionInput:
    key: str
    factor_definitions: tuple[FactorDefinition, ...]
    factor_values: tuple[FactorValue, ...]
    weight: Decimal

@dataclass(frozen=True)
class RiskDimensionScore:
    key: str
    score: Decimal | None
    completed_count: int
    total_count: int
    missing_factor_keys: tuple[str, ...]
    missing_required_factor_keys: tuple[str, ...]

def score_dimension(dimension: RiskDimensionInput) -> RiskDimensionScore: ...
```

Require non-empty dimension and factor keys. Preserve factor-definition order in both missing-key tuples. Compute the arithmetic mean from entered values with `Decimal(sum(values)) / Decimal(len(values))`; do not quantize it.

- [ ] **Step 4: Run the provisional-score tests and verify they pass**

Run the Step 2 command.

Expected: PASS.

- [ ] **Step 5: Add failing malformed-factor tests**

Add `RiskDimensionValidationTests`, with subtests proving that `score_dimension` raises `InvalidRiskScoringInput` for:

- `True`, `False`, `0`, `6`, `1.0`, and `"3"` factor values;
- duplicate factor-definition keys;
- duplicate factor-value keys;
- one defined key omitted from `factor_values`;
- one value key not present in `factor_definitions`;
- an empty dimension key or factor key;
- a `required` value whose exact type is not `bool`;
- an empty factor-definition tuple.

Assert stable message fragments such as `factor value`, `duplicate factor definition`, `factor keys do not match`, and `key must not be blank`, without pinning full exception prose.

- [ ] **Step 6: Run the validation tests and verify they fail for the missing guards**

Run:

```bash
DEBUG=true uv run python manage.py test apps.risk.tests.test_scoring.RiskDimensionValidationTests --settings=config.test_settings --verbosity 2
```

Expected: FAIL on the first guard not yet implemented.

- [ ] **Step 7: Implement factor and key-set validation**

Validate keys and value types before arithmetic. Require the definition-key set and value-key set to match exactly; explicit `FactorValue(key, None)` represents missing business data, while an omitted entry is malformed caller input. Check `type(value) is int` so booleans are rejected, and require `type(required) is bool`.

- [ ] **Step 8: Run all risk-scoring tests and verify Task 1 passes**

Run:

```bash
DEBUG=true uv run python manage.py test apps.risk.tests.test_scoring --settings=config.test_settings --verbosity 2
```

Expected: PASS.

- [ ] **Step 9: Commit Task 1**

```bash
git add apps/risk
git commit -m "feat: add provisional risk dimension scoring"
```

### Task 2: Combined Score, Required-Input Gate, and Formal Grade

**Files:**
- Modify: `apps/risk/scoring.py`
- Modify: `apps/risk/tests/test_scoring.py`

**Interfaces:**
- Consumes: Task 1's `RiskDimensionInput`, `RiskDimensionScore`, `score_dimension`, and `InvalidRiskScoringInput`.
- Produces: `FactorReference`, `GradeBand`, `RiskScoreResult`, and `calculate_risk_score(*, likelihood: RiskDimensionInput, consequence: RiskDimensionInput, grade_bands: tuple[GradeBand, ...]) -> RiskScoreResult`.

- [ ] **Step 1: Write failing tests for complete and incomplete combined results**

Add `RiskScoreCalculationTests` covering:

```python
def test_missing_required_factor_suppresses_combined_score_and_grade(self):
    result = calculate_risk_score(
        likelihood=likelihood_with_runtime_none,
        consequence=complete_consequence,
        grade_bands=standard_grade_bands,
    )
    self.assertIsNone(result.combined_score)
    self.assertIsNone(result.grade_key)
    self.assertEqual(
        result.missing_required_factors,
        (FactorReference("likelihood", "runtime"),),
    )
```

Also assert that:

- complete likelihood and consequence inputs with weights `0.5`/`0.5` produce the exact unquantized weighted `Decimal` score;
- an optional missing factor does not suppress the combined score;
- a dimension with `score=None` suppresses the combined score even when it has no required factors;
- likelihood and consequence dimension keys must differ.

- [ ] **Step 2: Run the calculation tests and verify the missing-interface failure**

Run:

```bash
DEBUG=true uv run python manage.py test apps.risk.tests.test_scoring.RiskScoreCalculationTests --settings=config.test_settings --verbosity 2
```

Expected: FAIL because `calculate_risk_score` and its result types do not exist.

- [ ] **Step 3: Implement combined-result types and the required-input gate**

Add these frozen dataclasses and signature:

```python
@dataclass(frozen=True)
class FactorReference:
    dimension_key: str
    factor_key: str

@dataclass(frozen=True)
class GradeBand:
    key: str
    lower_bound: Decimal
    upper_bound: Decimal
    upper_inclusive: bool = False

@dataclass(frozen=True)
class RiskScoreResult:
    likelihood: RiskDimensionScore
    consequence: RiskDimensionScore
    missing_required_factors: tuple[FactorReference, ...]
    combined_score: Decimal | None
    grade_key: str | None

def calculate_risk_score(
    *,
    likelihood: RiskDimensionInput,
    consequence: RiskDimensionInput,
    grade_bands: tuple[GradeBand, ...],
) -> RiskScoreResult: ...
```

Call `score_dimension` for both inputs. Preserve likelihood missing-required references before consequence references. Return `combined_score=None` and `grade_key=None` when a required factor is missing or either dimension score is `None`. For complete inputs, compute the weighted score and perform minimal interval matching against the supplied bands; Task 2 Steps 5–7 harden the band configuration before the public interface is complete.

- [ ] **Step 4: Run the calculation tests and verify the required-input behaviors pass**

Run the Step 2 command.

Expected: tests that do not yet depend on grade-band validation PASS; grade tests may still fail.

- [ ] **Step 5: Write failing tests for weight and grade-band validation**

Add `RiskConfigurationValidationTests` proving that:

- negative weights and weights totaling `Decimal("0.9999999999999999999999999999")` are rejected;
- integer, float, NaN, and infinite weights are rejected instead of being coerced;
- the current standard bands map exact combined scores 1, 2, 3, 4, and 5 to `low`, `medium`, `high`, `very_high`, and `very_high`;
- a repeating dimension average remains unquantized and is graded from the unquantized value;
- empty bands, duplicate/blank grade keys, non-`Decimal`/non-finite bounds, reversed bands, gaps, overlaps, a non-1 first lower bound, a non-5 final upper bound, an inclusive non-final band, or a non-inclusive final band are rejected;
- a valid band set is exactly `(low [1,2), medium [2,3), high [3,4), very_high [4,5])` with the final upper bound included.

- [ ] **Step 6: Run configuration tests and verify they fail for missing validation**

Run:

```bash
DEBUG=true uv run python manage.py test apps.risk.tests.test_scoring.RiskConfigurationValidationTests --settings=config.test_settings --verbosity 2
```

Expected: FAIL on the first missing weight or grade-band guard.

- [ ] **Step 7: Implement weight validation and grade matching**

Require both weights to be finite `Decimal` values, non-negative, and total exactly `Decimal("1")`. Require finite `Decimal` band bounds. Validate that ordered bands continuously cover 1 through 5, with lower bounds inclusive, upper bounds exclusive except the final inclusive upper bound. Match the unquantized combined score to exactly one band; otherwise raise `InvalidRiskScoringInput`.

- [ ] **Step 8: Run the complete risk-scoring suite**

Run:

```bash
DEBUG=true uv run python manage.py test apps.risk.tests.test_scoring --settings=config.test_settings --verbosity 2
```

Expected: PASS.

- [ ] **Step 9: Commit Task 2**

```bash
git add apps/risk/scoring.py apps/risk/tests/test_scoring.py
git commit -m "feat: calculate complete risk scores and grades"
```

### Task 3: Reconcile Project State and Verify the Slice

**Files:**
- Modify: `CONTEXT.md`
- Modify: `STATUS.md`
- Modify: `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`
- Modify: `docs/superpowers/specs/2026-12-08-risk-scoring-calculation-core-design.md`

**Interfaces:**
- Consumes: Task 2's passing public calculation interface and exact verification results.
- Produces: durable project documentation that records the calculation core as a partial Task 11 delivery while preserving all business, identity, data, MES, and production gates.

- [ ] **Step 1: Draft durable project documentation without claiming verification**

Record the following facts without marking Task 11 complete:

- `apps.risk.scoring` is an internal pure calculation service with explicit configuration and immutable results;
- missing required factors hide combined score and grade, and no missing value is defaulted low;
- the service has no model, page, API, permissions, audit, MES, historical-query, reminder, or maintenance-plan integration;
- Task 9 equipment-engineer review remains the next data step;
- pilot calibration, final rule approval, identity/authorization, real data and production readiness remain open.

Keep the design status as `用户已批准` until all checks below pass.

- [ ] **Step 2: Run focused and full verification**

Run:

```bash
DEBUG=true uv run python manage.py test apps.risk.tests.test_scoring --settings=config.test_settings --verbosity 2
DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 1
DEBUG=true uv run python manage.py check --settings=config.test_settings
DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings
git diff --check
./scripts/codex-check
```

Expected: all risk tests and the full suite PASS; system check reports no issues; migration check reports `No changes detected`; diff check is silent; `codex-check` reports PASS.

- [ ] **Step 3: Record exact results and mark the design implemented**

Update the `STATUS.md` verification section with the actual focused/full test counts and command results from Step 2. If every required check passed, change the design status from `用户已批准` to `已实现并验证`. If any check failed, leave the status unchanged and stop for diagnosis.

- [ ] **Step 4: Re-run documentation gates and inspect the final scope**

Run:

```bash
git diff --check
./scripts/codex-check
git status --short
git diff --stat origin/main
git diff origin/main -- apps/risk CONTEXT.md STATUS.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md docs/superpowers/specs/2026-12-08-risk-scoring-calculation-core-design.md
```

Expected: both documentation gates PASS; only the approved risk-scoring package/tests and scoped project documentation changed; there are no models, migrations, settings, pages, APIs, or unrelated edits.

- [ ] **Step 5: Commit Task 3**

```bash
git add CONTEXT.md STATUS.md docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md docs/superpowers/specs/2026-12-08-risk-scoring-calculation-core-design.md
git commit -m "docs: record risk scoring core delivery"
```

- [ ] **Step 6: Verify the committed branch is clean**

Run:

```bash
git status --short --branch
git log --oneline --decorate -4
```

Expected: clean `codex/task11-risk-scoring-core` branch with the design/plan commit followed by the three implementation commits.
