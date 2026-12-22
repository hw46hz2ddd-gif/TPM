"""Locate literal page references and assess a single model against their evidence."""
from dataclasses import dataclass

from .document_input import clean
from .document_pages import Catalog, Claims, Page, PageKey, Positions, claims


@dataclass(frozen=True)
class Location:
    key: PageKey
    page: Page | None
    missing: str | None
    related: Positions
    possible: Positions
    identity_risk: Positions


@dataclass(frozen=True)
class Side:
    model: str
    groups: tuple[Claims, ...]
    affected: Positions
    state: str


def locate(catalog: Catalog, key: PageKey) -> Location:
    document, revision, label = map(clean, key)
    if document is None or revision is None or label is None:
        raise ValueError("请提供完整的文件名称、版本和页码")
    key = document, revision, label
    page = catalog.page_for(key)
    files = catalog.file_positions(document)
    missing = None
    if page is None:
        if not files:
            missing = "document"
        elif not catalog.version_positions(document, revision):
            missing = "revision"
        else:
            missing = "page"
    related = []
    for pos in files:
        row = catalog.data.rows[pos - 1]
        if ((row.revision is not None and row.revision != revision)
                or (row.page is not None and row.page != label)):
            related.append(pos)
    possible = []
    for pos in catalog.unlocated:
        row = catalog.data.rows[pos - 1]
        fields = row.document, row.revision, row.page
        if any(fields) and all(value is None or value == wanted for value, wanted in zip(fields, key)):
            possible.append(pos)
    identity_risk = ()
    if page is not None:
        named_groups = {group.manufacturer for group in page.groups if group.manufacturer is not None}
        identity_risk = tuple(pos for pos in possible if catalog.data.rows[pos - 1].manufacturer not in named_groups)
    return Location(key, page, missing, tuple(related), tuple(possible), identity_risk)


def assess_model(catalog: Catalog, location: Location, model: str) -> Side:
    model = clean(model)
    if model is None:
        raise ValueError("请提供待核对的型号")
    page_groups = location.page.groups if location.page else ()
    groups = tuple(claims(catalog.data, group, model) for group in page_groups)
    candidates = list(location.possible)
    for group in page_groups:
        candidates.extend(group.positions)
    affected = []
    for pos in sorted(candidates):
        row = catalog.data.rows[pos - 1]
        if row.valid:
            continue
        if row.kind in ("partial", "exclude") and row.members_valid and model not in row.models:
            continue
        affected.append(pos)
    if location.page is None:
        state = "affected" if location.possible else "absent"
    elif location.page.ambiguous:
        state = "ambiguous"
    elif groups[0].state == "conflict":
        state = "conflict"
    elif affected or location.identity_risk:
        state = "affected"
    else:
        state = groups[0].state
    return Side(model, groups, tuple(affected), state)
