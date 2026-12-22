"""Group the complete candidate list by trusted signal and owner identities."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .signal_input import Prepared, Row

SignalKey = tuple[str, str, str]
ValuePositions = tuple[tuple[str, tuple[int, ...]], ...]

_AUXILIARY_FIELDS = ("reference", "sheet", "number", "note")


@dataclass(frozen=True)
class Rule:
    condition: str
    reset: str
    positions: tuple[int, ...]


@dataclass(frozen=True)
class Group:
    key: SignalKey
    owner_key: str | None
    rows: tuple[Row, ...]
    rules: tuple[Rule, ...]
    condition_values: ValuePositions
    reset_values: ValuePositions


@dataclass(frozen=True)
class Origin:
    reference: str | None
    sheet: str | None
    positions: tuple[int, ...]


@dataclass(frozen=True)
class Duplicate:
    key: SignalKey
    owner_key: str | None
    rule: Rule
    origins: tuple[Origin, ...]
    unknown_origin_positions: tuple[int, ...]

    @property
    def positions(self) -> tuple[int, ...]:
        return self.rule.positions


@dataclass(frozen=True)
class Conflict:
    key: SignalKey
    owner_key: str
    conflicting_fields: tuple[str, ...]
    positions: tuple[int, ...]


@dataclass(frozen=True)
class Ambiguity:
    key: SignalKey
    rules: tuple[Rule, ...]
    positions: tuple[int, ...]


@dataclass(frozen=True)
class Catalog:
    prepared: Prepared
    groups: tuple[Group, ...]
    duplicates: tuple[Duplicate, ...]
    conflicts: tuple[Conflict, ...]
    ambiguous: tuple[Ambiguity, ...]
    problem_positions: tuple[int, ...]
    row_counts: tuple[int, int, int, int, int, int, int, int, int]
    group_counts: tuple[int, int, int, int, int, int, int]
    quality: int


def build_catalog(prepared: Prepared) -> Catalog:
    """Retain input positions for all rule evidence, including partial rows."""
    rows = prepared.rows
    assets = {row.asset_key for row in rows if row.asset_key is not None}
    signals = set()
    group_rows = defaultdict(list)
    for row in rows:
        if not row.located:
            continue
        key = (row.asset_key, row.source, row.signal)
        signals.add(key)
        if row.owner_state != "invalid":
            group_rows[key, row.owner_key].append(row)

    groups = tuple(_build_group(key, owner_key, records) for (key, owner_key), records in group_rows.items())
    rows_by_position = {row.position: row for row in rows}
    duplicates = tuple(
        _duplicate(group, rule, rows_by_position)
        for group in groups
        for rule in group.rules
        if len(rule.positions) > 1
    )
    conflicts = []
    ambiguous = []
    for group in groups:
        if group.owner_key is not None:
            conflict = _conflict(group)
            if conflict is not None:
                conflicts.append(conflict)
        elif len(group.rules) > 1:
            positions = tuple(sorted(position for rule in group.rules for position in rule.positions))
            ambiguous.append(Ambiguity(group.key, group.rules, positions))

    problem_positions = {row.position for row in rows if row.issues}
    for problem in (*duplicates, *conflicts, *ambiguous):
        problem_positions.update(problem.positions)

    located = sum(row.located for row in rows)
    valid = sum(row.valid for row in rows)
    omitted = sum(row.owner_state == "omitted" for row in rows)
    invalid = sum(row.owner_state == "invalid" for row in rows)
    auxiliary = sum(any(issue.field in _AUXILIARY_FIELDS for issue in row.issues) for row in rows)
    row_counts = (
        len(rows), located, len(rows) - located, valid, len(rows) - valid,
        omitted, invalid, auxiliary, len(problem_positions),
    )
    unmarked = sum(group.owner_key is None for group in groups)
    group_counts = (
        len(assets), len(signals), len(groups) - unmarked, unmarked,
        len(duplicates), len(conflicts), len(ambiguous),
    )

    if not prepared.header.valid:
        quality = 1
    elif not rows:
        quality = 2
    elif valid < len(rows) or invalid or conflicts or ambiguous:
        quality = 3
    elif duplicates or auxiliary:
        quality = 4
    else:
        quality = 5

    return Catalog(
        prepared, groups, duplicates, tuple(conflicts), tuple(ambiguous),
        tuple(sorted(problem_positions)), row_counts, group_counts, quality,
    )


def _build_group(key: SignalKey, owner_key: str | None, rows: list[Row]) -> Group:
    conditions = defaultdict(list)
    resets = defaultdict(list)
    complete_rules = defaultdict(list)
    for row in rows:
        if row.condition is not None:
            conditions[row.condition].append(row.position)
        if row.reset is not None:
            resets[row.reset].append(row.position)
        if row.condition is not None and row.reset is not None:
            complete_rules[row.condition, row.reset].append(row.position)

    return Group(
        key, owner_key, tuple(rows),
        tuple(Rule(condition, reset, tuple(positions)) for (condition, reset), positions in complete_rules.items()),
        tuple((value, tuple(positions)) for value, positions in conditions.items()),
        tuple((value, tuple(positions)) for value, positions in resets.items()),
    )


def _duplicate(group: Group, rule: Rule, rows_by_position: dict[int, Row]) -> Duplicate:
    origins = defaultdict(list)
    unknown = []
    for position in rule.positions:
        row = rows_by_position[position]
        if any(issue.field in ("reference", "sheet") for issue in row.issues):
            unknown.append(position)
        else:
            raw = dict(row.raw)
            origins[raw["reference"], raw["sheet"]].append(position)
    return Duplicate(
        group.key, group.owner_key, rule,
        tuple(Origin(reference, sheet, tuple(positions)) for (reference, sheet), positions in origins.items()),
        tuple(unknown),
    )


def _conflict(group: Group) -> Conflict | None:
    fields = []
    involved = set()
    for field, values in (("condition", group.condition_values), ("reset", group.reset_values)):
        if len(values) > 1:
            fields.append(field)
            for _, positions in values:
                involved.update(positions)
    if fields:
        return Conflict(group.key, group.owner_key, tuple(fields), tuple(sorted(involved)))
    return None
