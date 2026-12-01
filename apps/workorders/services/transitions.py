from datetime import datetime

from django.contrib.auth.base_user import AbstractBaseUser
from django.db import transaction
from django.utils import timezone

from apps.assets.models import Asset
from apps.workorders.models import WorkOrder, WorkOrderStateEvent


class InvalidWorkOrderTransition(ValueError):
    """Raised when a requested work-order state change is not allowed."""


def create_work_order(
    *,
    asset: Asset,
    order_type: str,
    actor: AbstractBaseUser | None = None,
    occurred_at: datetime | None = None,
) -> WorkOrder:
    if order_type not in WorkOrder.OrderType.values:
        raise InvalidWorkOrderTransition(f"Unknown work-order type: {order_type}")

    event_time = occurred_at or timezone.now()
    with transaction.atomic():
        work_order = WorkOrder.objects.create(
            asset=asset,
            order_type=order_type,
        )
        WorkOrderStateEvent.objects.create(
            work_order=work_order,
            from_status="",
            to_status=WorkOrder.Status.PENDING,
            actor=actor,
            occurred_at=event_time,
        )
    return work_order
