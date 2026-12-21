"""Keep raw inputs for bounded reads even when a diagnostic hides the public counts."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field


@dataclass
class ReadEvidence:
    sequences: list[tuple] = field(default_factory=list)
    chains: list[tuple] = field(default_factory=list)
    drafts: list[tuple] = field(default_factory=list)
    review_numbers: list[tuple[int, int]] = field(default_factory=list)
    effective: list[tuple] = field(default_factory=list)


# One collector per checked attempt. Ordinary reads and writers do not collect evidence.
current: ContextVar[ReadEvidence | None] = ContextVar("maintenance_read_evidence", default=None)


@contextmanager
def collect():
    evidence = ReadEvidence()
    token = current.set(evidence)
    try:
        yield evidence
    finally:
        current.reset(token)


def record_sequence(version_id, name, rows):
    """Project the counter, last event and optional review ID from the query that pinned the event IDs."""
    evidence = current.get()
    if evidence is None:
        return
    head, _, counter_id, _, *review = rows[0]
    tail = max(((pk, number) for _, pk, _, number, *_ in rows if pk is not None),
               key=lambda pair: pair[1], default=None)
    evidence.sequences.append((version_id, name, counter_id, head or 0, tail, tuple(review)))
