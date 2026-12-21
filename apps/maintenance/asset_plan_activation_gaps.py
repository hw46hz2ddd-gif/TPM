"""Evidence needed before activation. These checks grant no authority."""

from uuid import UUID

from .activation_comparison import GapReport
from .activation_consistency import consistent_gaps

__all__ = ["GapReport", "read_plan_activation_gaps"]


def read_plan_activation_gaps(asset_id: UUID) -> GapReport:
    """Assess the latest draft and compare it with the last simulated submission."""
    return consistent_gaps(asset_id)
