"""Internal simulation only. No result authorizes plan activation or dispatch."""

from collections.abc import Callable
from uuid import UUID

from .simulation_chain import RoundKey
from .simulation_consistency import Observation, consistent_read, coordinates
from .simulation_history import ReviewDetail, ReviewHistory, detail_once, history_once
from .simulation_preparation import Preparation, SubmissionVersion, prepare_once
from .simulation_writes import RoundReceipt, decide_plan_review, submit_plan_review

__all__ = [
    "Preparation", "ReviewDetail", "ReviewHistory", "RoundKey", "RoundReceipt", "SubmissionVersion",
    "prepare_plan_review", "plan_review_history", "read_plan_review", "submit_plan_review", "decide_plan_review",
]


def _read[T](asset_id: UUID, query: Callable[[], T], number: int | None = None) -> T:
    def observe():
        evidence = coordinates(asset_id, number)
        return Observation(query(), evidence)
    return consistent_read(asset_id, number=number, read=observe)


def prepare_plan_review(asset_id: UUID) -> Preparation:
    return _read(asset_id, lambda: prepare_once(asset_id))


def plan_review_history(asset_id: UUID) -> ReviewHistory:
    return _read(asset_id, lambda: history_once(asset_id))


def read_plan_review(asset_id: UUID, *, number: int) -> ReviewDetail:
    return _read(asset_id, lambda: detail_once(asset_id, number=number), number)
