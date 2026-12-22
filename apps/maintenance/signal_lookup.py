"""Find candidate evidence for one completely located plan item."""

from __future__ import annotations

from dataclasses import dataclass

from .signal_catalog import Catalog, SignalKey
from .signal_input import Row


@dataclass(frozen=True)
class Matches:
    exact: tuple[Row, ...]
    direct: tuple[Row, ...]
    untagged: tuple[Row, ...]
    other: tuple[Row, ...]
    invalid: tuple[Row, ...]
    near_source: tuple[Row, ...]
    near_name: tuple[Row, ...]
    possible: tuple[Row, ...]


def lookup_signals(catalog: Catalog, *, key: SignalKey, owner_key: str) -> Matches:
    """Use the normalized asset and task keys supplied by the caller."""
    asset_key, source, signal = key
    exact = []
    direct = []
    untagged = []
    other = []
    invalid = []
    near_source = []
    near_name = []
    possible = []

    for row in catalog.prepared.rows:
        if row.asset_key is not None and row.asset_key != asset_key:
            continue

        if not row.located:
            if (
                row.source in (None, source)
                and row.signal in (None, signal)
                and row.owner_key in (None, owner_key)
            ):
                possible.append(row)
            continue

        if row.source == source and row.signal == signal:
            exact.append(row)
            if row.owner_state == "invalid":
                invalid.append(row)
                possible.append(row)
            elif row.owner_state == "omitted":
                untagged.append(row)
            elif row.owner_key == owner_key:
                direct.append(row)
            else:
                other.append(row)
        elif row.signal == signal:
            near_source.append(row)
        elif row.source == source:
            near_name.append(row)

    return Matches(
        exact=tuple(exact),
        direct=tuple(direct),
        untagged=tuple(untagged),
        other=tuple(other),
        invalid=tuple(invalid),
        near_source=tuple(near_source),
        near_name=tuple(near_name),
        possible=tuple(possible),
    )
