"""One transaction snapshot, or bounded verification inside caller-owned transactions."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import connection, transaction

from .asset_plan_selection import AssetRef
from .legacy_assets import Ownership, assign_assets, lookup_assets
from .legacy_catalog import CatalogIndex, load_catalog, match_task
from .legacy_rows import PreparedRow
from .models import CatalogReview
from .readiness_consistency import ReadCoordinates, _coordinates

if TYPE_CHECKING:
    from .legacy_preflight import BatchRead, LegacyPlanReport

type Reader = Callable[[UUID, tuple[PreparedRow, ...]], BatchRead]


@dataclass(frozen=True)
class BatchCoordinates:
    assets: dict[str, AssetRef | None]
    owners: tuple[Ownership, ...]
    catalog: CatalogIndex
    approval: tuple
    drafts: dict[UUID, ReadCoordinates]

    def matches(self, batch: BatchRead) -> bool:
        return (
            self == batch.evidence
            and self.owners == batch.owners and self.catalog == batch.catalog
            and self.drafts.keys() == batch.drafts.keys()
            and all(coord.matches(batch.drafts[pk]) for pk, coord in self.drafts.items())
        )


def _approval(catalog_id):
    # An unavailable catalog can change rounds or gain a decision while
    # retaining exactly the same outward diagnostic.
    latest = CatalogReview.objects.filter(version_id=catalog_id).order_by("-round_no").first()
    if latest is None:
        return ()
    return (
        latest.pk, latest.round_no, latest.status, latest.reference, latest.baseline_id, latest.identity_rule,
        tuple(latest.decisions.order_by("pk").values_list("pk", "stage", "passed", "reference", "reason")),
        tuple(latest.adjudications.order_by("pk").values_list("pk", "case_key", "outcome")),
    )


class _AssetDisappeared(Exception):
    pass


def coordinates(catalog_id: UUID, rows: tuple[PreparedRow, ...]) -> BatchCoordinates:
    assets = lookup_assets(rows)
    owners = assign_assets(rows, assets)
    catalog = load_catalog(catalog_id)
    return capture_evidence(rows, assets, owners, catalog)


def capture_evidence(rows, assets, owners, catalog) -> BatchCoordinates:
    # Keep the lookup and raw counters/tail IDs inside the attempt. Public
    # diagnostics intentionally hide these, so cannot verify them on their own.
    approval = _approval(catalog.catalog_id)
    drafts = {}
    for owner in owners:
        asset = owner.asset
        if not asset or asset.id in drafts or not match_task(owner.row, catalog).allow_draft:
            continue
        try:
            drafts[asset.id] = _coordinates(asset.id)
        except ValidationError as exc:
            if getattr(exc, "code", None) != "asset_not_found" or lookup_assets(rows) == assets:
                raise
            raise _AssetDisappeared from exc
    return BatchCoordinates(assets, owners, catalog, approval, drafts)


def checked_batch(catalog_id: UUID, rows: tuple[PreparedRow, ...], read: Reader) -> LegacyPlanReport:
    for _ in range(2):
        try:
            before = coordinates(catalog_id, rows)
            try:
                batch = read(catalog_id, rows)
            except ValidationError as exc:
                if getattr(exc, "code", None) != "asset_not_found" or lookup_assets(rows) == before.assets:
                    raise
                continue
            after = coordinates(catalog_id, rows)
        except _AssetDisappeared:
            continue
        if before == after and before.matches(batch):
            return batch.report
    raise ValidationError("预检期间资料已变化，请整批重试", code="preflight_changed")


def consistent_batch(catalog_id: UUID, rows: tuple[PreparedRow, ...], read: Reader) -> LegacyPlanReport:
    postgres = connection.vendor == "postgresql"
    if postgres and (connection.in_atomic_block or not connection.get_autocommit()):
        return checked_batch(catalog_id, rows, read)
    if connection.in_atomic_block:
        return read(catalog_id, rows).report
    # SQLite does not open a transaction on SELECT just because autocommit
    # was disabled manually. Django's atomic block also preserves caller writes.
    with transaction.atomic():
        if postgres:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        return read(catalog_id, rows).report
