"""Raw register values used by document preflight."""
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from django.core.exceptions import ValidationError

from apps.assets.models import Asset


@dataclass(frozen=True)
class Ledger:
    id: UUID
    asset_code: str
    name: str
    model: str
    manufacturer: str
    updated_at: datetime


def read_ledger(asset_id: UUID) -> Ledger:
    if isinstance(asset_id, UUID):
        row = Asset.objects.filter(pk=asset_id).values_list(
            "id", "asset_code", "name", "model", "manufacturer", "updated_at",
        ).first()
        if row is not None:
            return Ledger(*row)
    raise ValidationError("找不到指定设备。", code="asset_not_found")
