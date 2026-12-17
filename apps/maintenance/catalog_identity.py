"""Identify questions for engineering without inferring task equivalence."""

import json
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256

from .catalog_comparison import SourceItem

RULE = 1
Snapshot = dict[str, SourceItem]


@dataclass(frozen=True)
class IdentityCase:
    key: str
    kind: str
    reasons: tuple[str, ...]
    before: tuple[SourceItem, ...]
    after: tuple[SourceItem, ...]

    @property
    def sources(self) -> dict[str, list[int]]:
        return {"before": [r.id for r in self.before], "after": [r.id for r in self.after]}


def make_case(review_id: int, kind: str, reasons: tuple[str, ...],
              before: tuple[SourceItem, ...], after: tuple[SourceItem, ...]) -> IdentityCase:
    payload = [RULE, review_id, kind, reasons, [r.id for r in before], [r.id for r in after]]
    key = sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()
    return IdentityCase(key, kind, reasons, before, after)


def _groups(rows: Snapshot, keys: set[str]) -> dict[str, list[SourceItem]]:
    groups = defaultdict(list)
    for key in sorted(keys):
        row = rows[key]
        groups[row.item.description_cn].append(row)
    return groups


def cases_from_history(review_id: int, last_seen: Snapshot, previous: Snapshot,
                       current: Snapshot) -> tuple[IdentityCase, ...]:
    cases = []
    for key in sorted(last_seen.keys() & current.keys()):
        old, new = last_seen[key], current[key]
        reasons = []
        if key not in previous:
            reasons.append("returned")
        if old.item.description_cn != new.item.description_cn:
            reasons.append("description_changed")
        if reasons:
            cases.append(make_case(review_id, "same_id", tuple(reasons), (old,), (new,)))

    removed = _groups(last_seen, last_seen.keys() - current.keys())
    added = _groups(current, current.keys() - previous.keys())
    for text in sorted(removed.keys() & added.keys()):
        cases.append(make_case(review_id, "renumber", ("exact_description",),
                               tuple(removed[text]), tuple(added[text])))
    return tuple(cases)


def identity_cases(review_id: int, history: tuple[Snapshot, ...], current: Snapshot) -> tuple[IdentityCase, ...]:
    last_seen = {}
    for rows in history:
        last_seen.update(rows)
    return cases_from_history(review_id, last_seen, history[-1] if history else {}, current)
