from dataclasses import dataclass
from decimal import Decimal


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
