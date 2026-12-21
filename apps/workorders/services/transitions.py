from datetime import UTC, datetime
from uuid import UUID

from django.contrib.auth.base_user import AbstractBaseUser
from django.db import transaction
from django.utils import timezone

from apps.assets.models import Asset
from apps.workorders.models import (
    RepairDetails,
    WorkOrder,
    WorkOrderClassification,
    WorkOrderStateEvent,
)
from apps.workorders.services.classifications import (
    InvalidWorkOrderClassification,
    _validate_classification_for_included_transition,
    _validate_classification_for_withdrawal,
)
from apps.workorders.services.repairs import (
    InvalidRepairDetails,
    _validate_repair_details_for_closure,
    _validate_repair_details_for_submission,
)


class InvalidWorkOrderTransition(ValueError):
    """Raised when a requested work-order state change is not allowed."""


ALLOWED_TRANSITIONS = frozenset(
    {
        (WorkOrder.Status.PENDING, WorkOrder.Status.IN_PROGRESS),
        (WorkOrder.Status.PENDING, WorkOrder.Status.WITHDRAWN),
        (WorkOrder.Status.IN_PROGRESS, WorkOrder.Status.AWAITING_ACCEPTANCE),
        (WorkOrder.Status.IN_PROGRESS, WorkOrder.Status.WITHDRAWN),
        (WorkOrder.Status.AWAITING_ACCEPTANCE, WorkOrder.Status.IN_PROGRESS),
        (WorkOrder.Status.AWAITING_ACCEPTANCE, WorkOrder.Status.CLOSED),
    }
)


def _require_aware(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or not timezone.is_aware(value):
        raise InvalidWorkOrderTransition(f"{field} must be a timezone-aware datetime.")
    return value


def _event_time(occurred_at: datetime | None) -> datetime:
    if occurred_at is None:
        return timezone.now()
    return _require_aware(occurred_at, "occurred_at")


def create_work_order(
    *,
    asset: Asset,
    order_type: str,
    actor: AbstractBaseUser | None = None,
    occurred_at: datetime | None = None,
) -> WorkOrder:
    if order_type not in WorkOrder.OrderType.values:
        raise InvalidWorkOrderTransition(f"Unknown work-order type: {order_type}")

    event_time = _event_time(occurred_at)
    with transaction.atomic():
        work_order = WorkOrder.objects.create(
            asset=asset,
            order_type=order_type,
        )
        if order_type == WorkOrder.OrderType.REPAIR:
            RepairDetails.objects.create(work_order=work_order)
        if order_type in (
            WorkOrder.OrderType.REPAIR,
            WorkOrder.OrderType.RECTIFICATION,
        ):
            WorkOrderClassification.objects.create(work_order=work_order)
        WorkOrderStateEvent.objects.create(
            work_order=work_order,
            from_status="",
            to_status=WorkOrder.Status.PENDING,
            actor=actor,
            occurred_at=event_time,
        )
    return work_order


def transition_work_order(
    *,
    work_order_id: UUID,
    to_status: str,
    actor: AbstractBaseUser | None,
    expected_state_version: int,
    expected_repair_details_version: int | None = None,
    expected_classification_version: int | None = None,
    reason: str = "",
    execution_completed_at: datetime | None = None,
    occurred_at: datetime | None = None,
) -> WorkOrder:
    event_time = _event_time(occurred_at)
    if execution_completed_at is not None:
        _require_aware(execution_completed_at, "execution_completed_at")
    normalized_reason = (reason or "").strip()

    with transaction.atomic():
        work_order = WorkOrder.objects.select_for_update().get(pk=work_order_id)
        transition = (work_order.status, to_status)

        if work_order.state_version != expected_state_version:
            raise InvalidWorkOrderTransition(
                "The work order changed after it was read; refresh and retry."
            )
        if actor is None:
            raise InvalidWorkOrderTransition("A transition actor is required.")
        if to_status not in WorkOrder.Status.values:
            raise InvalidWorkOrderTransition(f"Unknown work-order status: {to_status}")
        if transition not in ALLOWED_TRANSITIONS:
            raise InvalidWorkOrderTransition(
                f"Cannot transition work order from {work_order.status} to {to_status}."
            )

        reason_required = (
            to_status == WorkOrder.Status.WITHDRAWN
            or transition
            == (WorkOrder.Status.AWAITING_ACCEPTANCE, WorkOrder.Status.IN_PROGRESS)
        )
        if reason_required and not normalized_reason:
            raise InvalidWorkOrderTransition(
                "A reason is required to return or withdraw a work order."
            )
        if to_status in (WorkOrder.Status.AWAITING_ACCEPTANCE, WorkOrder.Status.CLOSED):
            completed_at = (
                work_order.execution_completed_at
                if to_status == WorkOrder.Status.CLOSED
                else execution_completed_at
            )
            if completed_at is None:
                raise InvalidWorkOrderTransition(
                    "Execution completion time is required before acceptance."
                )
            if to_status == WorkOrder.Status.CLOSED:
                _require_aware(completed_at, "execution_completed_at")
            if completed_at.astimezone(UTC) > event_time.astimezone(UTC):
                raise InvalidWorkOrderTransition(
                    "Execution completion cannot follow submission or acceptance."
                )
            if to_status == WorkOrder.Status.CLOSED and work_order.state_events.filter(
                to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
                occurred_at__gt=event_time,
            ).exists():
                raise InvalidWorkOrderTransition("Acceptance cannot precede submission.")

        details = None
        if (
            work_order.order_type == WorkOrder.OrderType.REPAIR
            and to_status
            in (WorkOrder.Status.AWAITING_ACCEPTANCE, WorkOrder.Status.CLOSED)
        ):
            try:
                details = RepairDetails.objects.select_for_update().get(
                    work_order=work_order
                )
            except RepairDetails.DoesNotExist as error:
                raise InvalidWorkOrderTransition(
                    "Repair details are missing for this work order."
                ) from error
            if (
                expected_repair_details_version is None
                or details.details_version != expected_repair_details_version
            ):
                raise InvalidWorkOrderTransition(
                    "The repair details changed after they were read; refresh and retry."
                )
            try:
                if to_status == WorkOrder.Status.CLOSED:
                    _validate_repair_details_for_closure(details)
                else:
                    _validate_repair_details_for_submission(details)
            except InvalidRepairDetails as error:
                raise InvalidWorkOrderTransition(str(error)) from error

        if (
            work_order.order_type
            in (WorkOrder.OrderType.REPAIR, WorkOrder.OrderType.RECTIFICATION)
            and to_status
            in (
                WorkOrder.Status.AWAITING_ACCEPTANCE,
                WorkOrder.Status.WITHDRAWN,
                WorkOrder.Status.CLOSED,
            )
        ):
            try:
                classification = (
                    WorkOrderClassification.objects.select_for_update().get(
                        work_order=work_order
                    )
                )
            except WorkOrderClassification.DoesNotExist as error:
                raise InvalidWorkOrderTransition(
                    "Classification is missing for this work order."
                ) from error
            if (
                expected_classification_version is None
                or classification.classification_version
                != expected_classification_version
            ):
                raise InvalidWorkOrderTransition(
                    "The classification changed after it was read; refresh and retry."
                )
            try:
                if to_status == WorkOrder.Status.WITHDRAWN:
                    _validate_classification_for_withdrawal(classification)
                else:
                    _validate_classification_for_included_transition(
                        work_order=work_order,
                        classification=classification,
                        details=details,
                    )
            except InvalidWorkOrderClassification as error:
                raise InvalidWorkOrderTransition(str(error)) from error

        from_status = work_order.status
        update_fields = {"state_version", "status", "updated_at"}
        if to_status == WorkOrder.Status.AWAITING_ACCEPTANCE:
            work_order.execution_completed_at = execution_completed_at
            update_fields.add("execution_completed_at")
        if to_status == WorkOrder.Status.CLOSED:
            work_order.accepted_by = actor
            work_order.accepted_at = event_time
            update_fields.update({"accepted_by", "accepted_at"})

        work_order.status = to_status
        work_order.state_version += 1
        work_order.save(update_fields=update_fields)
        WorkOrderStateEvent.objects.create(
            work_order=work_order,
            from_status=from_status,
            to_status=to_status,
            actor=actor,
            reason=normalized_reason,
            execution_completed_at=work_order.execution_completed_at,
            occurred_at=event_time,
        )

    return work_order
