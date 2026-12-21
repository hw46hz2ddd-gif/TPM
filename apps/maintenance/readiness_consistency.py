"""One snapshot per check, including callers that already own a transaction."""

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import connection, transaction

from .applicability_history import review_for
from .asset_plan_history import AssetRef, _require_asset, _versions
from .asset_plan_selection import _current_numbers
from .readiness_results import ReadinessReport


@dataclass(frozen=True)
class ReadCoordinates:
    asset: AssetRef
    draft_id: int | None = None
    draft_number: int | None = None
    catalog_id: UUID | None = None
    approval_id: int | None = None
    round_no: int | None = None
    review_id: int | None = None
    review_number: int = 0
    config_number: int = 0
    config_tail: tuple[int, int] | None = None
    inspection_number: int = 0
    inspection_tail: tuple[int, int] | None = None
    exemption_number: int = 0
    exemption_tail: tuple[int, int] | None = None
    effective: tuple[tuple[UUID, int], ...] = ()

    def matches(self, report: ReadinessReport) -> bool:
        if self.asset != report.asset or self.draft_number != report.draft_number:
            return False
        if self.draft_number is None:
            return report.state == "draft_required"
        # A damaged source has no reportable coordinates beyond the draft.
        if report.catalog_id is None:
            return any(p.area in ("draft", "review") for p in report.problems)
        return (
            self.catalog_id == report.catalog_id and self.round_no == report.round_no
            and self.review_number == report.review_number
            and report.config_number in (None, self.config_number)
            and report.inspection_number in (None, self.inspection_number)
            and report.exemption_number in (None, self.exemption_number)
            and self.effective == tuple(sorted((t.template_id, t.current_number) for t in report.templates))
        )


def _coordinates(asset_id: UUID) -> ReadCoordinates:
    asset = _require_asset(asset_id)
    version = _versions(asset.id).select_related(
        "trigger_counter", "exemption_counter", "inspection_counter",
    ).first()
    if version is None:
        return ReadCoordinates(asset)
    review = review_for(version)
    keys = version.items.values_list("template_item__version__template_id", flat=True).distinct()
    effective = _current_numbers(list(keys))
    return ReadCoordinates(
        asset=asset, draft_id=version.pk, draft_number=version.number,
        catalog_id=version.catalog_id, approval_id=version.review_id, round_no=version.review.round_no,
        review_id=review.pk if review else None, review_number=review.number if review else 0,
        config_number=version.trigger_counter.number if hasattr(version, "trigger_counter") else 0,
        config_tail=version.trigger_batches.order_by("-number").values_list("pk", "number").first(),
        inspection_number=version.inspection_counter.number if hasattr(version, "inspection_counter") else 0,
        inspection_tail=version.inspection_batches.order_by("-number").values_list("pk", "number").first(),
        exemption_number=version.exemption_counter.number if hasattr(version, "exemption_counter") else 0,
        exemption_tail=version.exemptions.order_by("-number").values_list("pk", "number").first(),
        effective=tuple(sorted(effective.items())),
    )


def _checked_read(asset_id: UUID, read: Callable[[UUID], ReadinessReport]) -> ReadinessReport:
    # Drafts, reviews and evidence are append-only. Check even a diagnostic
    # response before reporting damage to a caller using READ COMMITTED.
    for _ in range(2):
        before = _coordinates(asset_id)
        report = read(asset_id)
        if before == _coordinates(asset_id) and before.matches(report):
            return report
    raise ValidationError("检查期间资料已变化，请刷新后重试。", code="readiness_changed")


def consistent_read(asset_id: UUID, read: Callable[[UUID], ReadinessReport]) -> ReadinessReport:
    if connection.vendor == "postgresql":
        if connection.in_atomic_block or not connection.get_autocommit():
            return _checked_read(asset_id, read)
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            return read(asset_id)
    if connection.in_atomic_block:
        return read(asset_id)
    with transaction.atomic():
        return read(asset_id)
