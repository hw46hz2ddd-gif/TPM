"""Select the latest draft's verified manufacturer document requirements."""

from collections import defaultdict
from dataclasses import dataclass

from .activation_current import Current
from .activation_items import Gap
from .applicability_results import Status
from .checklist_catalog import ChecklistCadence
from .document_pages import PageKey


@dataclass(frozen=True)
class DocumentItem:
    gap: Gap
    dependencies: tuple[Gap, ...]
    model: str | None
    key: PageKey | None
    missing: tuple[str, ...]
    reconfirm: bool


@dataclass(frozen=True)
class Selection:
    items: tuple[DocumentItem, ...]
    scope: str
    pending: bool
    total: int | None


def _document_item(gap, dependencies):
    values = dict(gap.values)
    document, revision, page, model = (
        values.get(field, "").strip() for field in ("document", "revision", "page", "model")
    )
    key = (document, revision, page) if document and revision and page else None
    missing = tuple(g.field for g in dependencies if g.code == "missing")
    return DocumentItem(gap, tuple(dependencies), model or None, key, missing,
                        any(g.code == "reconfirm" for g in dependencies))


def select_documents(current: Current) -> Selection:
    if current.state == "尚未建稿":
        return Selection((), "no_draft", False, None)
    if not current.rows or any(p.area in ("draft", "review") for p in current.problems):
        return Selection((), "unknown", False, None)
    if current.replacements:
        return Selection((), "reselect", False, None)

    dependencies = defaultdict(list)
    for gap in current.gaps:
        dependencies[gap.item_id, gap.position].append(gap)
    documents = sorted((g for g in current.gaps if g.kind == "external" and g.code == "document"),
                       key=lambda g: g.position)
    items = tuple(_document_item(g, dependencies[g.item_id, g.position]) for g in documents)
    undetermined = any(g.code == "judgment" or (g.code == "missing" and g.field == "rule")
                       for g in current.gaps)
    pending = undetermined or any("underlying" in item.missing for item in items)
    hidden = any(row.state == "unverified" and row.item.status != Status.EXCLUDED
                 and row.item.source.source.item.cadence == ChecklistCadence.OTHER for row in current.rows)
    scope = "partial" if current.problems else "known"
    return Selection(items, scope, pending, None if hidden or undetermined else len(items))
