from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction


class InvalidRiskScoringInput(ValueError):
    """Raised when risk-scoring configuration or inputs are malformed."""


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


def _validate_key(key: object) -> None:
    if not isinstance(key, str) or not key.strip():
        raise InvalidRiskScoringInput("key must not be blank")


def _validate_dimension(dimension: RiskDimensionInput) -> None:
    _validate_key(dimension.key)
    if not dimension.factor_definitions:
        raise InvalidRiskScoringInput("factor definitions must not be empty")

    definition_keys: list[str] = []
    for definition in dimension.factor_definitions:
        _validate_key(definition.key)
        if type(definition.required) is not bool:
            raise InvalidRiskScoringInput("required flag must be a boolean")
        if definition.key in definition_keys:
            raise InvalidRiskScoringInput("duplicate factor definition key")
        definition_keys.append(definition.key)

    value_keys: list[str] = []
    for factor in dimension.factor_values:
        _validate_key(factor.key)
        if factor.key in value_keys:
            raise InvalidRiskScoringInput("duplicate factor value key")
        value_keys.append(factor.key)
        if factor.value is not None and (
            type(factor.value) is not int or not 1 <= factor.value <= 5
        ):
            raise InvalidRiskScoringInput(
                "factor value must be an integer from 1 through 5 or None"
            )

    if set(definition_keys) != set(value_keys):
        raise InvalidRiskScoringInput("factor keys do not match definitions")


def _validate_weights(
    likelihood: RiskDimensionInput, consequence: RiskDimensionInput
) -> None:
    weights = (likelihood.weight, consequence.weight)
    if any(type(weight) is not Decimal or not weight.is_finite() for weight in weights):
        raise InvalidRiskScoringInput("weight must be a finite Decimal")
    if any(weight < 0 for weight in weights):
        raise InvalidRiskScoringInput("weight must not be negative")
    if sum((Fraction(weight) for weight in weights), Fraction()) != 1:
        raise InvalidRiskScoringInput("weights must total exactly 1")


def _validate_grade_bands(grade_bands: tuple[GradeBand, ...]) -> None:
    if not grade_bands:
        raise InvalidRiskScoringInput("grade bands must not be empty")

    keys: set[str] = set()
    for index, band in enumerate(grade_bands):
        if not isinstance(band.key, str) or not band.key.strip():
            raise InvalidRiskScoringInput("grade band key must not be blank")
        if band.key in keys:
            raise InvalidRiskScoringInput("grade band keys must be unique")
        keys.add(band.key)
        if (
            type(band.lower_bound) is not Decimal
            or type(band.upper_bound) is not Decimal
            or not band.lower_bound.is_finite()
            or not band.upper_bound.is_finite()
        ):
            raise InvalidRiskScoringInput(
                "grade band bounds must be finite Decimal values"
            )
        if type(band.upper_inclusive) is not bool:
            raise InvalidRiskScoringInput(
                "grade band upper_inclusive must be a boolean"
            )
        if band.lower_bound >= band.upper_bound:
            raise InvalidRiskScoringInput(
                "grade band lower bound must be less than its upper bound"
            )
        if index < len(grade_bands) - 1 and band.upper_inclusive:
            raise InvalidRiskScoringInput(
                "grade band upper bound may be inclusive only for the final band"
            )

    if grade_bands[0].lower_bound != Decimal("1"):
        raise InvalidRiskScoringInput("grade bands must start at 1")
    if grade_bands[-1].upper_bound != Decimal("5"):
        raise InvalidRiskScoringInput("grade bands must end at 5")
    if not grade_bands[-1].upper_inclusive:
        raise InvalidRiskScoringInput(
            "grade band final upper bound must be inclusive"
        )
    for earlier, later in zip(grade_bands, grade_bands[1:]):
        if earlier.upper_bound != later.lower_bound:
            raise InvalidRiskScoringInput(
                "grade bands must be continuous without gaps or overlaps"
            )


def _match_grade(
    exact_combined_score: Fraction, grade_bands: tuple[GradeBand, ...]
) -> GradeBand:
    matches = tuple(
        band
        for band in grade_bands
        if Fraction(band.lower_bound) <= exact_combined_score
        and (
            exact_combined_score < Fraction(band.upper_bound)
            or (
                band.upper_inclusive
                and exact_combined_score == Fraction(band.upper_bound)
            )
        )
    )
    if len(matches) != 1:
        raise InvalidRiskScoringInput(
            "combined score must match exactly one grade band"
        )
    return matches[0]


def _exact_dimension_score(dimension: RiskDimensionInput) -> Fraction:
    entered_values = tuple(
        factor.value for factor in dimension.factor_values if factor.value is not None
    )
    return Fraction(sum(entered_values), len(entered_values))


def score_dimension(dimension: RiskDimensionInput) -> RiskDimensionScore:
    _validate_dimension(dimension)
    values_by_key = {factor.key: factor.value for factor in dimension.factor_values}
    entered_values = [
        values_by_key[definition.key]
        for definition in dimension.factor_definitions
        if values_by_key[definition.key] is not None
    ]
    missing_factor_keys = tuple(
        definition.key
        for definition in dimension.factor_definitions
        if values_by_key[definition.key] is None
    )
    missing_required_factor_keys = tuple(
        definition.key
        for definition in dimension.factor_definitions
        if definition.required and values_by_key[definition.key] is None
    )
    score = (
        Decimal(sum(entered_values)) / Decimal(len(entered_values))
        if entered_values
        else None
    )

    return RiskDimensionScore(
        key=dimension.key,
        score=score,
        completed_count=len(entered_values),
        total_count=len(dimension.factor_definitions),
        missing_factor_keys=missing_factor_keys,
        missing_required_factor_keys=missing_required_factor_keys,
    )


def calculate_risk_score(
    *,
    likelihood: RiskDimensionInput,
    consequence: RiskDimensionInput,
    grade_bands: tuple[GradeBand, ...],
) -> RiskScoreResult:
    if likelihood.key == consequence.key:
        raise InvalidRiskScoringInput("dimension keys must differ")
    _validate_weights(likelihood, consequence)
    _validate_grade_bands(grade_bands)

    likelihood_score = score_dimension(likelihood)
    consequence_score = score_dimension(consequence)
    missing_required_factors = tuple(
        FactorReference(dimension.key, factor_key)
        for dimension, result in (
            (likelihood, likelihood_score),
            (consequence, consequence_score),
        )
        for factor_key in result.missing_required_factor_keys
    )

    if (
        missing_required_factors
        or likelihood_score.score is None
        or consequence_score.score is None
    ):
        return RiskScoreResult(
            likelihood=likelihood_score,
            consequence=consequence_score,
            missing_required_factors=missing_required_factors,
            combined_score=None,
            grade_key=None,
        )

    exact_combined_score = (
        _exact_dimension_score(likelihood) * Fraction(likelihood.weight)
        + _exact_dimension_score(consequence) * Fraction(consequence.weight)
    )
    combined_score = Decimal(exact_combined_score.numerator) / Decimal(
        exact_combined_score.denominator
    )
    grade = _match_grade(exact_combined_score, grade_bands)
    return RiskScoreResult(
        likelihood=likelihood_score,
        consequence=consequence_score,
        missing_required_factors=(),
        combined_score=combined_score,
        grade_key=grade.key,
    )
