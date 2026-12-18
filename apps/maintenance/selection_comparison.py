"""Compare verified rows in template order, independently of persistence."""

from dataclasses import dataclass
from itertools import zip_longest
from uuid import UUID

from .catalog_comparison import SourceItem
from .checklist_catalog import task_key
from .template_drafts import StepDraft


@dataclass(frozen=True)
class SelectionSource:
    template_index: int
    template_id: UUID
    number: int
    name: str
    source_ref: str
    source_version: str
    position: int
    source: SourceItem
    acceptance: str
    steps: tuple[StepDraft, ...]
    selection_index: int | None

    @property
    def selected(self) -> bool:
        return self.selection_index is not None

    @property
    def path(self) -> str:
        prefix = f"templates[{self.template_index}]"
        return f"{prefix}.item_ids[{self.selection_index}]" if self.selected else prefix


@dataclass(frozen=True)
class FieldDifference:
    path: str
    reference: str | None
    other: str | None


@dataclass(frozen=True)
class ComparedSource:
    row: SelectionSource
    differences: tuple[FieldDifference, ...]


@dataclass(frozen=True)
class TaskGroup:
    task_key: str
    reference: SelectionSource
    entries: tuple[ComparedSource, ...]


def _differences(reference: SelectionSource, other: SelectionSource):
    if reference.acceptance != other.acceptance:
        yield FieldDifference("acceptance", reference.acceptance, other.acceptance)
    for position, (left, right) in enumerate(zip_longest(reference.steps, other.steps), 1):
        for field in ("action", "standard", "pass_criteria", "result_requirement"):
            before = getattr(left, field) if left else None
            after = getattr(right, field) if right else None
            if before != after:
                yield FieldDifference(f"steps[{position}].{field}", before, after)


def compare_selections(sources: tuple[SelectionSource, ...]) -> tuple[TaskGroup, ...]:
    """Order groups by the first checked row, retaining earlier comparison rows."""
    references = {}
    candidates = {}
    for row in sources:
        key = task_key(row.source.item.task_id)
        candidates.setdefault(key, []).append(row)
        if row.selected:
            references.setdefault(key, row)

    groups = []
    for key, reference in references.items():
        entries = tuple(
            ComparedSource(row, tuple(_differences(reference, row))) for row in candidates[key]
        )
        groups.append(TaskGroup(key, reference, entries))
    return tuple(groups)
