"""Identity of the selected tasks, independent of ordering and draft-local IDs."""

from collections.abc import Iterable
from typing import TYPE_CHECKING

from .trigger_rules import encode
from .checklist_catalog import task_key
from .selection_comparison import SelectionSource

if TYPE_CHECKING:
    from .simulation_snapshot import Snapshot


def selection_key(rows: Iterable[SelectionSource]) -> tuple:
    return tuple(sorted((task_key(r.source.item.task_id), r.source.id, r.template_id, r.number, r.position)
                        for r in rows))


def _meaning(snapshot):
    return {
        row.task_key: (row.judgment.status, row.judgment.note,
                       encode(dict(row.config.values), compare=True) if row.config else None)
        for row in snapshot.rows
    }


def has_changes(previous: "Snapshot", current: "Snapshot") -> bool:
    return (selection_key(r.source for r in previous.rows) != selection_key(r.source for r in current.rows)
            or _meaning(previous) != _meaning(current)
            or previous.exemption.reason != current.exemption.reason
            or previous.exemption.reference != current.exemption.reference)
