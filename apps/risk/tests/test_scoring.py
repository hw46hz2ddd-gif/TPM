from dataclasses import FrozenInstanceError
from decimal import Decimal
from unittest import TestCase

from apps.risk.scoring import (
    FactorDefinition,
    FactorReference,
    FactorValue,
    GradeBand,
    InvalidRiskScoringInput,
    RiskDimensionInput,
    calculate_risk_score,
    score_dimension,
)


def _standard_grade_bands():
    return (
        GradeBand("low", Decimal("1"), Decimal("2")),
        GradeBand("medium", Decimal("2"), Decimal("3")),
        GradeBand("high", Decimal("3"), Decimal("4")),
        GradeBand(
            "very_high",
            Decimal("4"),
            Decimal("5"),
            upper_inclusive=True,
        ),
    )


class RiskDimensionScoringTests(TestCase):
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

    def test_all_missing_values_produce_no_dimension_score(self):
        result = score_dimension(
            RiskDimensionInput(
                key="consequence",
                factor_definitions=(
                    FactorDefinition("safety", required=True),
                    FactorDefinition("quality", required=False),
                ),
                factor_values=(
                    FactorValue("safety", None),
                    FactorValue("quality", None),
                ),
                weight=Decimal("0.5"),
            )
        )

        self.assertIsNone(result.score)
        self.assertEqual(result.completed_count, 0)
        self.assertEqual(result.total_count, 2)
        self.assertEqual(result.missing_factor_keys, ("safety", "quality"))
        self.assertEqual(result.missing_required_factor_keys, ("safety",))

    def test_optional_missing_factor_is_not_required_missing(self):
        result = score_dimension(
            RiskDimensionInput(
                key="likelihood",
                factor_definitions=(
                    FactorDefinition("age", required=True),
                    FactorDefinition("history", required=False),
                ),
                factor_values=(
                    FactorValue("age", 5),
                    FactorValue("history", None),
                ),
                weight=Decimal("0.5"),
            )
        )

        self.assertEqual(result.score, Decimal("5"))
        self.assertEqual(result.missing_factor_keys, ("history",))
        self.assertEqual(result.missing_required_factor_keys, ())

    def test_inputs_and_results_are_immutable(self):
        dimension = RiskDimensionInput(
            key="likelihood",
            factor_definitions=(FactorDefinition("age"),),
            factor_values=(FactorValue("age", 2),),
            weight=Decimal("0.5"),
        )
        result = score_dimension(dimension)

        with self.assertRaises(FrozenInstanceError):
            dimension.key = "changed"
        with self.assertRaises(FrozenInstanceError):
            result.score = Decimal("1")


class RiskDimensionValidationTests(TestCase):
    def test_rejects_invalid_factor_values(self):
        for invalid_value in (True, False, 0, 6, 1.0, "3"):
            with self.subTest(invalid_value=invalid_value):
                with self.assertRaisesRegex(
                    InvalidRiskScoringInput, "factor value"
                ):
                    score_dimension(
                        RiskDimensionInput(
                            key="likelihood",
                            factor_definitions=(FactorDefinition("age"),),
                            factor_values=(FactorValue("age", invalid_value),),
                            weight=Decimal("0.5"),
                        )
                    )

    def test_rejects_duplicate_factor_definition_keys(self):
        with self.assertRaisesRegex(
            InvalidRiskScoringInput, "duplicate factor definition"
        ):
            score_dimension(
                RiskDimensionInput(
                    key="likelihood",
                    factor_definitions=(
                        FactorDefinition("age"),
                        FactorDefinition("age"),
                    ),
                    factor_values=(FactorValue("age", 2),),
                    weight=Decimal("0.5"),
                )
            )

    def test_rejects_duplicate_factor_value_keys(self):
        with self.assertRaisesRegex(
            InvalidRiskScoringInput, "duplicate factor value"
        ):
            score_dimension(
                RiskDimensionInput(
                    key="likelihood",
                    factor_definitions=(FactorDefinition("age"),),
                    factor_values=(
                        FactorValue("age", 2),
                        FactorValue("age", 3),
                    ),
                    weight=Decimal("0.5"),
                )
            )

    def test_rejects_omitted_or_unknown_factor_value_keys(self):
        cases = (
            (
                (FactorDefinition("age"), FactorDefinition("runtime")),
                (FactorValue("age", 2),),
            ),
            (
                (FactorDefinition("age"),),
                (FactorValue("age", 2), FactorValue("runtime", 3)),
            ),
        )
        for definitions, values in cases:
            with self.subTest(definitions=definitions, values=values):
                with self.assertRaisesRegex(
                    InvalidRiskScoringInput, "factor keys do not match"
                ):
                    score_dimension(
                        RiskDimensionInput(
                            key="likelihood",
                            factor_definitions=definitions,
                            factor_values=values,
                            weight=Decimal("0.5"),
                        )
                    )

    def test_rejects_blank_dimension_or_factor_keys(self):
        cases = (
            RiskDimensionInput(
                key=" ",
                factor_definitions=(FactorDefinition("age"),),
                factor_values=(FactorValue("age", 2),),
                weight=Decimal("0.5"),
            ),
            RiskDimensionInput(
                key="likelihood",
                factor_definitions=(FactorDefinition(""),),
                factor_values=(FactorValue("", 2),),
                weight=Decimal("0.5"),
            ),
            RiskDimensionInput(
                key="likelihood",
                factor_definitions=(FactorDefinition("age"),),
                factor_values=(FactorValue(" ", 2),),
                weight=Decimal("0.5"),
            ),
        )
        for dimension in cases:
            with self.subTest(dimension=dimension):
                with self.assertRaisesRegex(
                    InvalidRiskScoringInput, "key must not be blank"
                ):
                    score_dimension(dimension)

    def test_rejects_non_boolean_required_flag(self):
        with self.assertRaisesRegex(
            InvalidRiskScoringInput, "required flag"
        ):
            score_dimension(
                RiskDimensionInput(
                    key="likelihood",
                    factor_definitions=(FactorDefinition("age", required=1),),
                    factor_values=(FactorValue("age", 2),),
                    weight=Decimal("0.5"),
                )
            )

    def test_rejects_empty_factor_definitions(self):
        with self.assertRaisesRegex(
            InvalidRiskScoringInput, "factor definitions"
        ):
            score_dimension(
                RiskDimensionInput(
                    key="likelihood",
                    factor_definitions=(),
                    factor_values=(),
                    weight=Decimal("0.5"),
                )
            )


class RiskScoreCalculationTests(TestCase):
    def test_missing_required_factor_suppresses_combined_score_and_grade(self):
        result = calculate_risk_score(
            likelihood=RiskDimensionInput(
                key="likelihood",
                factor_definitions=(
                    FactorDefinition("age"),
                    FactorDefinition("runtime"),
                ),
                factor_values=(
                    FactorValue("age", 2),
                    FactorValue("runtime", None),
                ),
                weight=Decimal("0.5"),
            ),
            consequence=RiskDimensionInput(
                key="consequence",
                factor_definitions=(FactorDefinition("safety"),),
                factor_values=(FactorValue("safety", 4),),
                weight=Decimal("0.5"),
            ),
            grade_bands=_standard_grade_bands(),
        )

        self.assertIsNone(result.combined_score)
        self.assertIsNone(result.grade_key)
        self.assertEqual(
            result.missing_required_factors,
            (FactorReference("likelihood", "runtime"),),
        )

    def test_complete_dimensions_produce_exact_unquantized_weighted_score(self):
        result = calculate_risk_score(
            likelihood=RiskDimensionInput(
                key="likelihood",
                factor_definitions=(
                    FactorDefinition("age"),
                    FactorDefinition("runtime"),
                    FactorDefinition("history"),
                ),
                factor_values=(
                    FactorValue("age", 1),
                    FactorValue("runtime", 2),
                    FactorValue("history", 3),
                ),
                weight=Decimal("0.5"),
            ),
            consequence=RiskDimensionInput(
                key="consequence",
                factor_definitions=(FactorDefinition("safety"),),
                factor_values=(FactorValue("safety", 4),),
                weight=Decimal("0.5"),
            ),
            grade_bands=_standard_grade_bands(),
        )

        self.assertEqual(result.combined_score, Decimal("3"))
        self.assertEqual(result.grade_key, "high")
        self.assertEqual(result.missing_required_factors, ())

    def test_optional_missing_factor_does_not_suppress_combined_score(self):
        result = calculate_risk_score(
            likelihood=RiskDimensionInput(
                key="likelihood",
                factor_definitions=(
                    FactorDefinition("age"),
                    FactorDefinition("history", required=False),
                ),
                factor_values=(
                    FactorValue("age", 2),
                    FactorValue("history", None),
                ),
                weight=Decimal("0.5"),
            ),
            consequence=RiskDimensionInput(
                key="consequence",
                factor_definitions=(FactorDefinition("safety"),),
                factor_values=(FactorValue("safety", 4),),
                weight=Decimal("0.5"),
            ),
            grade_bands=_standard_grade_bands(),
        )

        self.assertEqual(result.combined_score, Decimal("3"))
        self.assertEqual(result.grade_key, "high")
        self.assertEqual(result.missing_required_factors, ())

    def test_dimension_without_score_suppresses_combined_score(self):
        result = calculate_risk_score(
            likelihood=RiskDimensionInput(
                key="likelihood",
                factor_definitions=(FactorDefinition("history", required=False),),
                factor_values=(FactorValue("history", None),),
                weight=Decimal("0.5"),
            ),
            consequence=RiskDimensionInput(
                key="consequence",
                factor_definitions=(FactorDefinition("safety"),),
                factor_values=(FactorValue("safety", 4),),
                weight=Decimal("0.5"),
            ),
            grade_bands=_standard_grade_bands(),
        )

        self.assertIsNone(result.combined_score)
        self.assertIsNone(result.grade_key)
        self.assertEqual(result.missing_required_factors, ())

    def test_rejects_matching_dimension_keys(self):
        likelihood = RiskDimensionInput(
            key="risk",
            factor_definitions=(FactorDefinition("age"),),
            factor_values=(FactorValue("age", 2),),
            weight=Decimal("0.5"),
        )
        consequence = RiskDimensionInput(
            key="risk",
            factor_definitions=(FactorDefinition("safety"),),
            factor_values=(FactorValue("safety", 4),),
            weight=Decimal("0.5"),
        )

        with self.assertRaisesRegex(
            InvalidRiskScoringInput, "dimension keys must differ"
        ):
            calculate_risk_score(
                likelihood=likelihood,
                consequence=consequence,
                grade_bands=_standard_grade_bands(),
            )


class RiskConfigurationValidationTests(TestCase):
    def _dimension(self, key, value, weight=Decimal("0.5")):
        return RiskDimensionInput(
            key=key,
            factor_definitions=(FactorDefinition("factor"),),
            factor_values=(FactorValue("factor", value),),
            weight=weight,
        )

    def _calculate(
        self,
        *,
        likelihood_weight=Decimal("0.5"),
        consequence_weight=Decimal("0.5"),
        grade_bands=None,
    ):
        return calculate_risk_score(
            likelihood=self._dimension("likelihood", 2, likelihood_weight),
            consequence=self._dimension("consequence", 4, consequence_weight),
            grade_bands=(
                _standard_grade_bands() if grade_bands is None else grade_bands
            ),
        )

    def test_rejects_invalid_dimension_weights(self):
        invalid_weights = (
            Decimal("-0.5"),
            Decimal("0.4999999999999999999999999999"),
            1,
            0.5,
            Decimal("NaN"),
            Decimal("Infinity"),
            Decimal("-Infinity"),
        )
        for weight in invalid_weights:
            with self.subTest(weight=weight):
                with self.assertRaisesRegex(InvalidRiskScoringInput, "weight"):
                    self._calculate(likelihood_weight=weight)

    def test_rejects_weight_totals_that_round_to_one_in_decimal_context(self):
        rounded_to_one_totals = (
            (Decimal("1"), Decimal("1e-29")),
            (Decimal("0.99999999999999999999999999999"), Decimal("0")),
        )
        for likelihood_weight, consequence_weight in rounded_to_one_totals:
            with self.subTest(
                likelihood_weight=likelihood_weight,
                consequence_weight=consequence_weight,
            ):
                with self.assertRaisesRegex(InvalidRiskScoringInput, "weight"):
                    self._calculate(
                        likelihood_weight=likelihood_weight,
                        consequence_weight=consequence_weight,
                    )

    def test_standard_bands_include_each_exact_boundary(self):
        expected_grades = {
            1: "low",
            2: "medium",
            3: "high",
            4: "very_high",
            5: "very_high",
        }
        for score, expected_grade in expected_grades.items():
            with self.subTest(score=score):
                result = calculate_risk_score(
                    likelihood=self._dimension("likelihood", score),
                    consequence=self._dimension("consequence", score),
                    grade_bands=_standard_grade_bands(),
                )
                self.assertEqual(result.combined_score, Decimal(score))
                self.assertEqual(result.grade_key, expected_grade)

    def test_grade_matching_uses_unquantized_display_score(self):
        factor_definitions = tuple(
            FactorDefinition(f"factor_{index}") for index in range(200)
        )
        factor_values = (
            FactorValue("factor_0", 1),
            *tuple(
                FactorValue(f"factor_{index}", 2) for index in range(1, 200)
            ),
        )
        likelihood = RiskDimensionInput(
            key="likelihood",
            factor_definitions=factor_definitions,
            factor_values=factor_values,
            weight=Decimal("0.5"),
        )
        consequence = RiskDimensionInput(
            key="consequence",
            factor_definitions=factor_definitions,
            factor_values=factor_values,
            weight=Decimal("0.5"),
        )

        result = calculate_risk_score(
            likelihood=likelihood,
            consequence=consequence,
            grade_bands=_standard_grade_bands(),
        )

        self.assertEqual(result.combined_score, Decimal("1.995"))
        self.assertEqual(
            result.combined_score.quantize(Decimal("0.01")), Decimal("2.00")
        )
        self.assertEqual(result.grade_key, "low")

    def test_exact_weighted_threshold_is_not_changed_by_intermediate_rounding(self):
        likelihood = RiskDimensionInput(
            key="likelihood",
            factor_definitions=tuple(
                FactorDefinition(f"factor_{index}") for index in range(3)
            ),
            factor_values=(
                FactorValue("factor_0", 1),
                FactorValue("factor_1", 2),
                FactorValue("factor_2", 2),
            ),
            weight=Decimal("0.2"),
        )
        consequence = RiskDimensionInput(
            key="consequence",
            factor_definitions=tuple(
                FactorDefinition(f"factor_{index}") for index in range(3)
            ),
            factor_values=(
                FactorValue("factor_0", 3),
                FactorValue("factor_1", 3),
                FactorValue("factor_2", 4),
            ),
            weight=Decimal("0.8"),
        )

        result = calculate_risk_score(
            likelihood=likelihood,
            consequence=consequence,
            grade_bands=_standard_grade_bands(),
        )

        self.assertEqual(result.combined_score, Decimal("3"))
        self.assertEqual(result.grade_key, "high")

    def test_rejects_malformed_grade_bands(self):
        valid = _standard_grade_bands()
        malformed_cases = {
            "empty": (),
            "duplicate key": (valid[0], GradeBand("low", Decimal("2"), Decimal("5"), True)),
            "blank key": (GradeBand(" ", Decimal("1"), Decimal("5"), True),),
            "integer bound": (GradeBand("all", 1, Decimal("5"), True),),
            "float bound": (GradeBand("all", Decimal("1"), 5.0, True),),
            "nan bound": (GradeBand("all", Decimal("NaN"), Decimal("5"), True),),
            "infinite bound": (
                GradeBand("all", Decimal("1"), Decimal("Infinity"), True),
            ),
            "reversed": (GradeBand("all", Decimal("5"), Decimal("1"), True),),
            "gap": (
                GradeBand("low", Decimal("1"), Decimal("2")),
                GradeBand("high", Decimal("3"), Decimal("5"), True),
            ),
            "overlap": (
                GradeBand("low", Decimal("1"), Decimal("3")),
                GradeBand("high", Decimal("2"), Decimal("5"), True),
            ),
            "first lower": (GradeBand("all", Decimal("1.1"), Decimal("5"), True),),
            "last upper": (GradeBand("all", Decimal("1"), Decimal("4.9"), True),),
            "inclusive non-final": (
                GradeBand("low", Decimal("1"), Decimal("2"), True),
                GradeBand("rest", Decimal("2"), Decimal("5"), True),
            ),
            "exclusive final": (GradeBand("all", Decimal("1"), Decimal("5")),),
            "non-boolean inclusive": (
                GradeBand("all", Decimal("1"), Decimal("5"), 1),
            ),
        }
        for name, grade_bands in malformed_cases.items():
            with self.subTest(name=name):
                with self.assertRaisesRegex(
                    InvalidRiskScoringInput, "grade band"
                ):
                    self._calculate(grade_bands=grade_bands)
