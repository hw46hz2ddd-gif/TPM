"""Group candidate evidence within a single page and manufacturer."""
from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, replace
from operator import itemgetter

from .document_input import Issue, Prepared

PageKey = tuple[str, str, str]
Positions = tuple[int, ...]


@dataclass(frozen=True)
class Claims:
    yes: Positions
    no: Positions
    silent: Positions
    state: str


@dataclass(frozen=True)
class Conflict:
    model: str
    evidence: Claims


@dataclass(frozen=True)
class Overlap:
    model: str
    direction: str
    positions: Positions


@dataclass(frozen=True)
class Group:
    manufacturer: str | None
    positions: Positions
    duplicates: tuple[Positions, ...] = ()
    alternatives: tuple[Positions, ...] = ()
    overlaps: tuple[Overlap, ...] = ()
    conflicts: tuple[Conflict, ...] = ()


@dataclass(frozen=True)
class Page:
    key: PageKey
    groups: tuple[Group, ...]
    ambiguous: bool


@dataclass(frozen=True)
class Quality:
    total: int
    located: int
    unlocated: int
    valid: int
    invalid: int
    auxiliary: int
    affected: int


@dataclass(frozen=True)
class PageCounts:
    files: int
    versions: int
    pages: int
    duplicates: int
    conflict_pages: int
    ambiguous_pages: int


def _indexed(entries, key, default):
    index = bisect_left(entries, key, key=itemgetter(0))
    if index < len(entries) and entries[index][0] == key:
        return entries[index][1]
    return default


@dataclass(frozen=True)
class Catalog:
    data: Prepared
    pages: tuple[Page, ...]
    quality: Quality
    counts: PageCounts
    notices: tuple[Issue, ...]
    _files: tuple[tuple[str, Positions], ...]
    _versions: tuple[tuple[tuple[str, str], Positions], ...]
    _pages: tuple[tuple[PageKey, Page], ...]
    unlocated: Positions

    def file_positions(self, document: str) -> Positions:
        return _indexed(self._files, document, ())

    def version_positions(self, document: str, revision: str) -> Positions:
        return _indexed(self._versions, (document, revision), ())

    def page_for(self, key: PageKey) -> Page | None:
        return _indexed(self._pages, key, None)


def claims(data: Prepared, group: Group, model: str) -> Claims:
    yes, no, silent = [], [], []
    for pos in group.positions:
        row = data.rows[pos - 1]
        if not row.valid:
            continue
        if model in row.models:
            (no if row.kind == "exclude" else yes).append(pos)
        elif row.kind == "complete":
            no.append(pos)
        else:
            silent.append(pos)
    if yes and no:
        state = "conflict"
    elif yes:
        state = "yes"
    elif no:
        state = "no"
    else:
        state = "unknown"
    return Claims(tuple(yes), tuple(no), tuple(silent), state)


def _group(data, positions):
    rows = [data.rows[pos - 1] for pos in positions]
    ranges = defaultdict(lambda: defaultdict(list))
    for row in rows:
        if row.valid and not any(i.field in ("source_ref", "sheet") for i in row.issues):
            scope = row.kind, frozenset(row.models)
            source = row.evidence, row.source_ref, row.sheet
            ranges[scope][source].append(row.position)
    duplicates = []
    alternatives = []
    for sources in ranges.values():
        duplicates.extend(tuple(group) for group in sources.values() if len(group) > 1)
        if len(sources) > 1:
            alternatives.append(tuple(sorted(pos for group in sources.values() for pos in group)))
    group = Group(rows[0].manufacturer, tuple(positions), tuple(sorted(duplicates)), tuple(sorted(alternatives)))
    overlaps = []
    conflicts = []
    for model in sorted({m for row in rows if row.valid for m in row.models}):
        evidence = claims(data, group, model)
        if evidence.state == "conflict":
            conflicts.append(Conflict(model, evidence))
        for direction, shared in (("yes", evidence.yes), ("no", evidence.no)):
            if len(shared) > 1:
                overlaps.append(Overlap(model, direction, shared))
    return replace(group, overlaps=tuple(overlaps), conflicts=tuple(conflicts))


def _page_notices(page):
    def issues(positions, field, code, reason, advice):
        return (Issue(p, None, field, code, reason, advice) for p in positions)

    for group in page.groups:
        if page.ambiguous:
            yield from issues(group.positions, "manufacturer", "ambiguous",
                              "本页文件身份有歧义", "请核对各行对应的厂家文件")
        if group.manufacturer is None:
            yield from issues(group.positions, "manufacturer", "unnamed",
                              "未核实资料制造商", "请核对原件上的制造商名称")
        for positions in group.duplicates:
            yield from issues(positions, "evidence", "duplicate", "声明重复待核", "请核对原件与重复声明")
        for positions in group.alternatives:
            yield from issues(positions, "evidence", "alternative", "范围一致，依据不同", "请逐项核对各出处")
        for conflict in group.conflicts:
            evidence = conflict.evidence
            yield from issues(evidence.yes + evidence.no, "models", "conflict",
                              f"型号 {conflict.model} 的适用依据冲突", "请逐行核对正反声明及其原文")


def _position_index(mapping):
    return tuple(sorted((key, tuple(positions)) for key, positions in mapping.items()))


def analyze_pages(data: Prepared) -> Catalog:
    grouped = defaultdict(lambda: defaultdict(list))
    files = defaultdict(list)
    versions = defaultdict(list)
    unlocated = []
    for row in data.rows:
        if row.document is not None:
            files[row.document].append(row.position)
            if row.revision is not None:
                versions[row.document, row.revision].append(row.position)
        if not row.located:
            unlocated.append(row.position)
        else:
            key = row.document, row.revision, row.page
            grouped[key][row.manufacturer or row.position].append(row.position)
    pages = []
    for key, makers in grouped.items():
        groups = tuple(_group(data, pos) for pos in makers.values())
        pages.append(Page(key, groups, len(groups) > 1))
    notices = tuple(sorted((i for page in pages for i in _page_notices(page)), key=lambda i: i.position))
    affected = {row.position for row in data.rows if row.issues}
    affected.update(i.position for i in notices if i.code in ("duplicate", "ambiguous", "conflict"))
    auxiliary_fields = {"manufacturer", "summary", "source_ref", "sheet", "number"}
    auxiliary = sum(any(i.field in auxiliary_fields for i in row.issues) for row in data.rows)
    total = len(data.rows)
    valid = sum(row.valid for row in data.rows)
    quality = Quality(total, total - len(unlocated), len(unlocated), valid, total - valid, auxiliary, len(affected))
    counts = PageCounts(len(files), len(versions), len(pages),
                        sum(len(g.duplicates) for p in pages for g in p.groups),
                        sum(any(g.conflicts for g in p.groups) for p in pages),
                        sum(p.ambiguous for p in pages))
    return Catalog(data, tuple(pages), quality, counts, notices, _position_index(files), _position_index(versions),
                   tuple(sorted((p.key, p) for p in pages)), tuple(unlocated))
