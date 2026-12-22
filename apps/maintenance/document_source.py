"""Raw register values used by document preflight."""
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class Ledger:
    id: UUID
    asset_code: str
    name: str
    model: str
    manufacturer: str
    updated_at: datetime
