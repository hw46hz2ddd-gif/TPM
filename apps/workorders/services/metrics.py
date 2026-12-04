from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from uuid import UUID

from django.core.exceptions import ObjectDoesNotExist
from django.utils import timezone

from apps.workorders.models import RepairDetails, WorkOrder, WorkOrderClassification


class DowntimeDataStatus(StrEnum):
    COMPLETE = "complete"
    NOT_STOPPED = "not_stopped"
    MISSING = "missing"


@dataclass(frozen=True, slots=True)
class FailureEventMetric:
    work_order_id: UUID
    asset_id: UUID
    asset_code: str
    production_line: str
    work_order_status: str
    event_at: datetime | None
    downtime_duration: timedelta | None
    downtime_status: DowntimeDataStatus


@dataclass(frozen=True, slots=True)
class FailureMetricsReport:
    period_start: datetime
    period_end: datetime
    valid_failure_count: int
    total_unplanned_downtime: timedelta
    missing_downtime_count: int
    unattributed_failure_count: int
    events: tuple[FailureEventMetric, ...]
    unattributed_events: tuple[FailureEventMetric, ...]


def _validate_period(
    period_start: datetime,
    period_end: datetime,
) -> tuple[datetime, datetime]:
    if not isinstance(period_start, datetime) or not isinstance(
        period_end,
        datetime,
    ):
        raise ValueError("period_start and period_end must be datetime instances")
    if not timezone.is_aware(period_start) or not timezone.is_aware(period_end):
        raise ValueError("period_start and period_end must be timezone-aware")
    period_start_utc = period_start.astimezone(UTC)
    period_end_utc = period_end.astimezone(UTC)
    if period_start_utc >= period_end_utc:
        raise ValueError("period_start must be earlier than period_end")
    return period_start_utc, period_end_utc


def _repair_details(work_order: WorkOrder) -> RepairDetails | None:
    try:
        return work_order.repair_details
    except ObjectDoesNotExist:
        return None


def _event_at(details: RepairDetails | None) -> datetime | None:
    if details is None:
        return None
    if details.occurrence_status == RepairDetails.OccurrenceStatus.KNOWN:
        return details.occurred_at
    if details.occurrence_status == RepairDetails.OccurrenceStatus.UNKNOWN:
        return details.discovered_at
    return None


def _downtime(
    details: RepairDetails | None,
) -> tuple[timedelta | None, DowntimeDataStatus]:
    if details is None:
        return None, DowntimeDataStatus.MISSING
    if details.production_impact == RepairDetails.ProductionImpact.NOT_STOPPED:
        return None, DowntimeDataStatus.NOT_STOPPED
    if (
        details.production_impact == RepairDetails.ProductionImpact.STOPPED
        and details.stopped_at is not None
        and details.recovered_at is not None
    ):
        return (
            details.recovered_at - details.stopped_at,
            DowntimeDataStatus.COMPLETE,
        )
    return None, DowntimeDataStatus.MISSING


def _event_metric(work_order: WorkOrder) -> FailureEventMetric:
    details = _repair_details(work_order)
    downtime_duration, downtime_status = _downtime(details)
    return FailureEventMetric(
        work_order_id=work_order.pk,
        asset_id=work_order.asset_id,
        asset_code=work_order.asset.asset_code,
        production_line=work_order.asset.production_line,
        work_order_status=work_order.status,
        event_at=_event_at(details),
        downtime_duration=downtime_duration,
        downtime_status=downtime_status,
    )


def query_failure_metrics(
    *,
    period_start: datetime,
    period_end: datetime,
    asset_id: UUID | None = None,
    production_line: str | None = None,
) -> FailureMetricsReport:
    period_start_utc, period_end_utc = _validate_period(period_start, period_end)

    work_orders = (
        WorkOrder.objects.filter(
            order_type=WorkOrder.OrderType.REPAIR,
            classification__event_classification=(
                WorkOrderClassification.EventClassification.VALID_FAILURE
            ),
        )
        .exclude(status=WorkOrder.Status.WITHDRAWN)
        .select_related("asset", "repair_details")
    )
    if asset_id is not None:
        work_orders = work_orders.filter(asset_id=asset_id)
    if production_line is not None:
        work_orders = work_orders.filter(asset__production_line=production_line)

    normalized = tuple(_event_metric(work_order) for work_order in work_orders)
    events = tuple(
        sorted(
            (
                event
                for event in normalized
                if event.event_at is not None
                and period_start_utc
                <= event.event_at.astimezone(UTC)
                < period_end_utc
            ),
            key=lambda event: (event.event_at, event.work_order_id),
        )
    )
    unattributed_events = tuple(
        sorted(
            (event for event in normalized if event.event_at is None),
            key=lambda event: event.work_order_id,
        )
    )
    total_unplanned_downtime = sum(
        (
            event.downtime_duration
            for event in events
            if event.downtime_status == DowntimeDataStatus.COMPLETE
            and event.downtime_duration is not None
        ),
        timedelta(0),
    )
    missing_downtime_count = sum(
        event.downtime_status == DowntimeDataStatus.MISSING for event in events
    )

    return FailureMetricsReport(
        period_start=period_start,
        period_end=period_end,
        valid_failure_count=len(events),
        total_unplanned_downtime=total_unplanned_downtime,
        missing_downtime_count=missing_downtime_count,
        unattributed_failure_count=len(unattributed_events),
        events=events,
        unattributed_events=unattributed_events,
    )
