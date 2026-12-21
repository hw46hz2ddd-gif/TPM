"""Internal simulation only. No result authorizes plan activation or dispatch."""

from uuid import UUID

from .simulation_chain import RoundKey
from .simulation_consistency import consistent_read
from .simulation_history import ReviewDetail, ReviewHistory, detail_once, history_once
from .simulation_preparation import Preparation, SubmissionVersion, prepare_once
from .simulation_writes import RoundReceipt, decide_plan_review, submit_plan_review

__all__ = [
    "Preparation", "ReviewDetail", "ReviewHistory", "RoundKey", "RoundReceipt", "SubmissionVersion",
    "prepare_plan_review", "plan_review_history", "read_plan_review", "submit_plan_review", "decide_plan_review",
]


def prepare_plan_review(asset_id: UUID) -> Preparation:
    return consistent_read(asset_id, number=None, read=lambda: prepare_once(asset_id))


def plan_review_history(asset_id: UUID) -> ReviewHistory:
    return consistent_read(asset_id, number=None, read=lambda: history_once(asset_id))


def read_plan_review(asset_id: UUID, *, number: int) -> ReviewDetail:
    return consistent_read(asset_id, number=number, read=lambda: detail_once(asset_id, number=number))
