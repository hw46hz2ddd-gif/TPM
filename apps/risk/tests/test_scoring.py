from dataclasses import FrozenInstanceError
from decimal import Decimal
from unittest import TestCase

from apps.risk.scoring import (
    FactorDefinition,
    FactorValue,
    InvalidRiskScoringInput,
    RiskDimensionInput,
    score_dimension,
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
