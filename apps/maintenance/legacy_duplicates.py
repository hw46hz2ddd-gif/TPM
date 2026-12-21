"""Preserve duplicate tasks and identify only the rows contributing to each conflict."""

from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations
from uuid import UUID

from .legacy_assets import Ownership
from .legacy_rows import Issue
from .legacy_rules import LegacyParameters, compare_parameters


@dataclass(frozen=True)
class DuplicateGroup:
    asset_id: UUID
    task_key: str
    positions: tuple[int, ...]
    conflicts: tuple[Issue, ...]


def _text(row, name):
    value = getattr(row.raw, name)
    if isinstance(value, str) and not any(i.path == name for i in row.issues):
        return value.strip() or None
    return None


def _conflicts(rows, parameters):
    fields = defaultdict(dict)
    for row in rows:
        fields["description_cn"][row.position] = row.description
        fields["responsible"][row.position] = row.responsible
        fields["cadence"][row.position] = row.cadence
        for name in ("period_text", "reference"):
            fields[name][row.position] = _text(row, name)

    positions = defaultdict(set)
    for name, values in fields.items():
        present = {p: v for p, v in values.items() if v is not None}
        if len(set(present.values())) > 1:
            positions[name].update(present)
    for left, right in combinations(rows, 2):
        a, b = left.position, right.position
        for diff in compare_parameters(parameters[a], parameters[b]):
            positions[f"parameters.{diff.field}"].update((a, b))
    return tuple(
        Issue("duplicate_conflict", path, "请逐行核实旧资料差异", tuple(sorted(related)))
        for path, related in sorted(positions.items())
    )


def find_duplicates(
    owners: tuple[Ownership, ...], parameters: dict[int, LegacyParameters],
) -> tuple[DuplicateGroup, ...]:
    groups = defaultdict(list)
    for owner in owners:
        if owner.asset and owner.row.task_key:
            groups[owner.asset.id, owner.row.task_key].append(owner.row)
    return tuple(
        DuplicateGroup(asset_id, key, tuple(r.position for r in rows), _conflicts(rows, parameters))
        for (asset_id, key), rows in groups.items() if len(rows) > 1
    )
