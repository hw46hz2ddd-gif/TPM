"""Read-only comparison of two explicitly selected, registered checklist catalogs."""

import re
from dataclasses import dataclass
from uuid import UUID

from django.core.exceptions import ValidationError

from .checklist_catalog import (
    SHEET_CADENCES,
    ChecklistCatalogItem,
    ChecklistResponsible,
    task_key,
)
from .models import CatalogItem, CatalogVersion
from .template_validation import CatalogIdentity


@dataclass(frozen=True)
class VersionRef:
    id: UUID
    identity: CatalogIdentity


@dataclass(frozen=True)
class SourceItem:
    id: int
    version: VersionRef
    item: ChecklistCatalogItem


@dataclass(frozen=True)
class ItemChange:
    before: ChecklistCatalogItem
    after: ChecklistCatalogItem
    fields: tuple[str, ...]

    @property
    def description_changed(self) -> bool:
        return "description_cn" in self.fields


@dataclass(frozen=True)
class RenumberCandidates:
    description_cn: str
    removed: tuple[ChecklistCatalogItem, ...]
    added: tuple[ChecklistCatalogItem, ...]


@dataclass(frozen=True)
class CatalogComparison:
    before: VersionRef
    after: VersionRef
    added: tuple[ChecklistCatalogItem, ...]
    removed: tuple[ChecklistCatalogItem, ...]
    changed: tuple[ItemChange, ...]
    unchanged_count: int
    renumber_candidates: tuple[RenumberCandidates, ...]


def _version_ref(version: CatalogVersion) -> VersionRef:
    if (
        not re.fullmatch(r"[0-9a-fA-F]{64}", version.sha256)
        or not version.parser_version.strip()
        or not version.source_ref.strip()
    ):
        raise ValidationError(f"目录 {version.pk} 的版本追溯信息不完整。", code="catalog_inconsistent")
    return VersionRef(version.pk, CatalogIdentity(version.sha256, version.parser_version))


def load_snapshots(ids: set[UUID]) -> dict[UUID, dict[str, SourceItem]]:
    versions = {v.pk: _version_ref(v) for v in CatalogVersion.objects.filter(pk__in=ids)}
    if versions.keys() != ids:
        raise ValidationError("找不到指定的目录版本。", code="catalog_not_found")
    by_version = {version_id: {} for version_id in ids}
    coordinates = set()
    cadences = dict(SHEET_CADENCES)
    for row in CatalogItem.objects.filter(version_id__in=ids):
        items = by_version[row.version_id]
        key = task_key(row.task_id)
        cadence = cadences.get(row.sheet_name)
        location = (row.version_id, row.sheet_name, row.source_row_number)
        if (
            location in coordinates
            or not key
            or key != row.task_key
            or key in items
            or not row.description_cn.strip()
            or cadence != row.cadence
            or row.responsible not in ChecklistResponsible
        ):
            raise ValidationError(
                f"目录 {row.version_id} 的 {row.sheet_name} 第 {row.source_row_number} 行不一致。",
                code="catalog_inconsistent",
            )
        coordinates.add(location)
        item = ChecklistCatalogItem(
            sheet_name=row.sheet_name,
            source_row_number=row.source_row_number,
            cadence=cadence,
            task_id=row.task_id,
            description_cn=row.description_cn,
            responsible=ChecklistResponsible(row.responsible),
        )
        items[key] = SourceItem(row.pk, versions[row.version_id], item)

    for version_id, items in by_version.items():
        if {source.item.sheet_name for source in items.values()} != cadences.keys():
            raise ValidationError(f"目录 {version_id} 缺少来源表条目。", code="catalog_inconsistent")
    return by_version


def _by_description(items: tuple[ChecklistCatalogItem, ...]) -> dict[str, list[ChecklistCatalogItem]]:
    groups = {}
    for item in items:
        groups.setdefault(item.description_cn, []).append(item)
    return groups


def _renumber_candidates(
    removed: tuple[ChecklistCatalogItem, ...], added: tuple[ChecklistCatalogItem, ...]
) -> tuple[RenumberCandidates, ...]:
    # Keep both sides intact. Equal descriptions do not prove a one-to-one mapping.
    old = _by_description(removed)
    new = _by_description(added)
    return tuple(
        RenumberCandidates(description, tuple(old[description]), tuple(new[description]))
        for description in sorted(old.keys() & new.keys())
    )


def compare_catalog_versions(before_id: UUID, after_id: UUID) -> CatalogComparison:
    """Compare by canonical ID without inferring approval or linking task history."""
    snapshots = load_snapshots({before_id, after_id})
    before = {key: row.item for key, row in snapshots[before_id].items()}
    after = {key: row.item for key, row in snapshots[after_id].items()}
    common = before.keys() & after.keys()
    changed = []
    for key in sorted(common):
        old, new = before[key], after[key]
        fields = tuple(
            field for field in ("description_cn", "responsible", "cadence")
            if getattr(old, field) != getattr(new, field)
        )
        if fields:
            changed.append(ItemChange(old, new, fields))

    added = tuple(after[key] for key in sorted(after.keys() - before.keys()))
    removed = tuple(before[key] for key in sorted(before.keys() - after.keys()))
    return CatalogComparison(
        before=next(iter(snapshots[before_id].values())).version,
        after=next(iter(snapshots[after_id].values())).version,
        added=added,
        removed=removed,
        changed=tuple(changed),
        unchanged_count=len(common) - len(changed),
        renumber_candidates=_renumber_candidates(removed, added),
    )
