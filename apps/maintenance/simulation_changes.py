"""Identity of the selected tasks, independent of ordering and draft-local IDs."""

from collections.abc import Iterable

from .checklist_catalog import task_key
from .selection_comparison import SelectionSource


def selection_key(rows: Iterable[SelectionSource]) -> tuple:
    return tuple(sorted((task_key(r.source.item.task_id), r.source.id, r.template_id, r.number, r.position)
                        for r in rows))
