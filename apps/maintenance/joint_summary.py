"""Reconcile candidate quality, requirements, items, impact and formal gap counts."""

from collections import Counter
from dataclasses import dataclass

from .activation_current import Current
from .activation_items import Gap
from .calendar_coverage import Coverage
from .document_pages import Catalog as DocumentCatalog
from .joint_evidence import Check
from .joint_items import ALL, Finding, Item
from .joint_scope import Scope
from .joint_sources import Sections
from .roster_coverage import RosterCoverage
from .signal_catalog import Catalog as SignalCatalog

_QUALITY_TITLES = (
    "表头无效", "已提供空清单", "存在需核实的资料",
    "存在覆盖或完整性问题", "仅有提示", "已提供记录未发现异常",
)
_COVERAGE_CODES = {"missing", "outside", "duplicate", "different_evidence", "boundary", "overflow", "insufficient"}
_DOCUMENT_RANKS = {"invalid_header": 1, "empty": 2, "review": 3, "notice": 5, "clean": 6}
_SIGNAL_RANKS = (1, 2, 3, 5, 6)


@dataclass(frozen=True)
class Quality:
    ranks: tuple[int | None, ...]
    warnings: tuple[str, ...]
    calendar: Coverage | None
    roster: RosterCoverage | None
    documents: DocumentCatalog | None
    signals: SignalCatalog | None

    @property
    def titles(self) -> tuple[str, ...]:
        return tuple(_QUALITY_TITLES[rank - 1] if rank else "未提供" for rank in self.ranks)

    @property
    def problems(self) -> tuple[str, ...]:
        return tuple(kind for kind, rank in zip(ALL, self.ranks) if rank is not None and rank <= 4)

    @property
    def provided(self) -> tuple[str, ...]:
        return tuple(kind for kind, rank in zip(ALL, self.ranks) if rank is not None)

    @property
    def absent(self) -> tuple[str, ...]:
        return tuple(kind for kind, rank in zip(ALL, self.ranks) if rank is None)


@dataclass(frozen=True)
class Demand:
    required_kinds: tuple[str, ...]
    known: int | None
    total: int | None
    supplied: int | None
    missing: int | None
    done: int | None
    partial: int | None
    blocked: int | None


@dataclass(frozen=True)
class Detail:
    rows: int | None
    required: int | None
    counts: tuple[int, ...] | None
    none: tuple[int, ...]
    excluded: tuple[int, ...]
    pending: tuple[int, ...]
    unverified: tuple[int, ...]
    status: str
    device: tuple[Gap, ...]
    reference: tuple[Gap, ...]


@dataclass(frozen=True)
class Collection:
    kind: str
    item_ids: tuple[int, ...]
    advice: str


@dataclass(frozen=True)
class Restore:
    item_id: int
    kinds: tuple[str, ...]
    blockers: tuple[str, ...]
    advice: str


@dataclass(frozen=True)
class Index:
    single: tuple[Finding, ...]
    cross: tuple[Finding, ...]
    missing: tuple[Check, ...]
    collect: tuple[Collection, ...]
    restore: tuple[Restore, ...]
    affected_ids: tuple[int, ...]


@dataclass(frozen=True)
class Summary:
    quality: Quality
    demand: Demand
    detail: Detail
    index: Index
    formal: tuple[int | None, int | None, int | None]


def _coverage_rank(data, issues) -> tuple[int, bool]:
    trace = {"sheet", "number"}
    warning = any(i.field in trace for i in issues)
    if not data.header.valid:
        return 1, warning
    if not data.rows:
        return 2, warning
    # An empty interval alone cannot establish that a shift is missing.
    codes = {i.code for i in issues if i.field not in trace and i.code != "gap"}
    if codes - _COVERAGE_CODES:
        return 3, warning
    if codes:
        return 4, warning
    return (5 if warning else 6), warning


def _quality(sections: Sections) -> Quality:
    calendar = sections.calendar and sections.calendar.coverage
    roster = sections.roster and sections.roster.coverage
    documents = sections.documents and sections.documents.catalog
    signals = sections.signals and sections.signals.catalog
    day, day_warning = _coverage_rank(calendar.data, calendar.issues) if calendar else (None, False)
    shift, shift_warning = _coverage_rank(roster.timed.data, roster.issues) if roster else (None, False)
    doc_warning = documents and (
        documents.quality.auxiliary
        or any(i.code in ("duplicate", "alternative", "unnamed") for i in documents.notices)
        or any(i.code == "duplicate_member" for i in documents.data.issues)
    )
    # The signal catalog counts auxiliary-field diagnostics independently of conflicts.
    signal_warning = signals and (signals.duplicates or signals.row_counts[7])
    ranks = (day, shift, documents and _DOCUMENT_RANKS[sections.documents.quality_state],
             signals and _SIGNAL_RANKS[signals.quality - 1])
    hints = day_warning, shift_warning, doc_warning, signal_warning
    warnings = tuple(kind for kind, flag in zip(ALL, hints) if flag)
    return Quality(ranks, warnings, calendar, roster, documents, signals)


def _demand(scope: Scope, items: tuple[Item, ...]) -> Demand:
    if scope.known is None:
        return Demand((), None, None, None, None, None, None, None)
    checks = [check for item in items for check in item.checks]
    progress = Counter(c.progress for c in checks if c.provided)
    missing = sum(not c.provided for c in checks)
    kinds = {c.kind for c in checks}
    required = tuple(kind for kind in ALL if kind in kinds)
    return Demand(required, scope.known, scope.total, progress.total(), missing,
                  progress["done"], progress["partial"], progress["blocked"])


_COLLECT = {
    "calendar": "请收集候选工厂日历",
    "roster": "请收集候选班表",
    "documents": "请收集候选厂家资料清单",
    "signals": "请收集候选设备信号清单",
}


def _restore(item: Item):
    for check in item.checks:
        if check.progress != "blocked":
            continue
        if check.kind in ("calendar", "roster"):
            advice = check.native.advice
        else:
            advice = "。".join(dict.fromkeys(f.advice for f in check.native.findings))
        yield Restore(item.item_id, (check.kind,), check.blockers, advice)

    # An attributed date can fall outside the calendar even though both
    # independent checks completed. Other blockers already have a source action.
    if "attributed_outside" in item.cross.blockers:
        day = item.cross.days.attributed
        yield Restore(item.item_id, ("calendar", "roster"), ("attributed_outside",),
                      f"{day.day} 归属日，{day.advice}")


def _index(items: tuple[Item, ...]) -> Index:
    single, cross = [], []
    for item in items:
        for finding in item.issues:
            (single if len(finding.kinds) == 1 else cross).append(finding)
    missing = tuple(c for item in items for c in item.checks if not c.provided)
    collect = []
    for kind in ALL:
        ids = tuple(c.item_id for c in missing if c.kind == kind)
        if ids:
            collect.append(Collection(kind, ids, _COLLECT[kind]))
    restore = tuple(action for item in items for action in _restore(item))
    # One item can need several kinds of action. Preserve the draft's order.
    affected = tuple(dict.fromkeys(item.item_id for item in items if item.rank in (1, 2, 3, 4)))
    return Index(tuple(single), tuple(cross), missing, tuple(collect), restore, affected)


def _detail(scope: Scope, items: tuple[Item, ...]) -> Detail:
    def by_state(state):
        return tuple(i.item_id for i in items if i.requirement.state == state)

    ranks = Counter(item.rank for item in items)
    counts = tuple(ranks[rank] for rank in range(1, 6)) if scope.known is not None else None
    # A manufacturer requirement can be known while its underlying rule is pending.
    pending = tuple(i.item_id for i in items if i.requirement.pending)
    return Detail(
        len(items) if counts is not None else None, sum(counts) if counts is not None else None, counts,
        by_state("none"), by_state("excluded"), pending, by_state("unverified"),
        scope.status, scope.device, scope.reference,
    )


def summarize_joint(scope: Scope, sections: Sections, items: tuple[Item, ...], current: Current) -> Summary:
    return Summary(_quality(sections), _demand(scope, items), _detail(scope, items), _index(items), current.counts)
