"""Select candidate requirements from the current draft's verified activation gaps."""

from collections import defaultdict
from dataclasses import dataclass

from .activation_current import Current
from .activation_items import Gap
from .applicability_results import Status
from .readiness_results import ReadinessRow


@dataclass(frozen=True)
class Requirement:
    row: ReadinessRow
    kinds: tuple[str, ...]
    pending: bool
    state: str
    gaps: tuple[Gap, ...]


@dataclass(frozen=True)
class Scope:
    rows: tuple[Requirement, ...]
    status: str
    known: int | None
    total: int | None
    device: tuple[Gap, ...]
    reference: tuple[Gap, ...]


_SOURCES = (
    ("calendar", {"calendar"}),
    ("roster", {"schedule", "overnight"}),
    ("documents", {"document"}),
    ("signals", {"signal"}),
)


def _requirement(row: ReadinessRow, gaps: tuple[Gap, ...]) -> Requirement:
    if row.state == "unverified":
        return Requirement(row, (), False, "unverified", gaps)
    if row.item.status == Status.EXCLUDED:
        return Requirement(row, (), False, "excluded", gaps)
    external = {g.code for g in gaps if g.kind == "external"}
    kinds = tuple(kind for kind, codes in _SOURCES if external & codes)
    pending = any(
        g.code == "judgment" or (g.code == "missing" and g.field in ("rule", "underlying"))
        for g in gaps
    )
    state = "required" if kinds else "pending" if pending else "none"
    return Requirement(row, kinds, pending, state, gaps)


def select_requirements(current: Current) -> Scope:
    by_item = defaultdict(list)
    for gap in current.gaps:
        by_item[gap.item_id].append(gap)
    device = tuple(by_item[None])
    if current.replacements or not current.rows:
        status = "damaged" if current.problems else "reselect" if current.replacements else "no_draft"
        return Scope((), status, None, None, device, current.reference)
    rows = tuple(_requirement(row, tuple(by_item[row.item.plan_item_id])) for row in current.rows)
    known = sum(len(req.kinds) for req in rows)
    # A damaged device exemption cannot change the requirements of verified rows.
    uncertain = any(req.pending or req.state == "unverified" for req in rows)
    status = "partial" if current.problems else "pending" if uncertain else "known"
    return Scope(rows, status, known, None if uncertain else known, device, current.reference)
