from datetime import datetime
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from apps.workorders.models import RepairDetails, WorkOrder, WorkOrderClassification


class InvalidRepairDetails(ValueError):
    """Raised when repair details cannot be updated or are inconsistent."""


def _validate_repair_details_for_submission(details: RepairDetails) -> None:
    _normalize_and_validate_values(
        discovered_at=details.discovered_at,
        occurrence_status=details.occurrence_status,
        occurred_at=details.occurred_at,
        production_impact=details.production_impact,
        stopped_at=details.stopped_at,
        recovered_at=details.recovered_at,
        repair_actions=details.repair_actions,
        treatment_result=details.treatment_result,
        cause_status=details.cause_status,
        failure_cause=details.failure_cause,
        equipment_status=details.equipment_status,
    )
    if details.discovered_at is None:
        raise InvalidRepairDetails("Discovery time is required before submission.")
    if details.occurrence_status == RepairDetails.OccurrenceStatus.UNRECORDED:
        raise InvalidRepairDetails(
            "Occurrence status is required before submission."
        )
    if details.production_impact == RepairDetails.ProductionImpact.UNRECORDED:
        raise InvalidRepairDetails(
            "Production impact is required before submission."
        )
    if not details.repair_actions.strip():
        raise InvalidRepairDetails("Repair actions are required before submission.")
    if not details.treatment_result.strip():
        raise InvalidRepairDetails("Treatment result is required before submission.")
    if details.cause_status == RepairDetails.CauseStatus.UNRECORDED:
        raise InvalidRepairDetails("Cause status is required before submission.")
    if details.equipment_status == RepairDetails.EquipmentStatus.UNRECORDED:
        raise InvalidRepairDetails(
            "Equipment status is required before submission."
        )


def _validate_repair_details_for_closure(details: RepairDetails) -> None:
    _validate_repair_details_for_submission(details)
    if details.equipment_status != RepairDetails.EquipmentStatus.RESTORED:
        raise InvalidRepairDetails(
            "Equipment must be restored before the repair work order can close."
        )


def _normalize_and_validate_values(
    *,
    discovered_at: datetime | None,
    occurrence_status: str,
    occurred_at: datetime | None,
    production_impact: str,
    stopped_at: datetime | None,
    recovered_at: datetime | None,
    repair_actions: str,
    treatment_result: str,
    cause_status: str,
    failure_cause: str,
    equipment_status: str,
) -> dict[str, object]:
    raw_actions = repair_actions or ""
    raw_result = treatment_result or ""
    normalized_actions = raw_actions.strip()
    normalized_result = raw_result.strip()
    normalized_cause = (failure_cause or "").strip()

    if raw_actions and not normalized_actions:
        raise InvalidRepairDetails("Repair actions cannot contain only whitespace.")
    if raw_result and not normalized_result:
        raise InvalidRepairDetails("Treatment result cannot contain only whitespace.")

    timestamps = {
        "discovered_at": discovered_at,
        "occurred_at": occurred_at,
        "stopped_at": stopped_at,
        "recovered_at": recovered_at,
    }
    for field_name, value in timestamps.items():
        if value is not None and timezone.is_naive(value):
            raise InvalidRepairDetails(
                f"{field_name} must include timezone information."
            )

    if occurrence_status not in RepairDetails.OccurrenceStatus.values:
        raise InvalidRepairDetails("Unknown occurrence status.")
    occurrence_matches = (
        occurrence_status == RepairDetails.OccurrenceStatus.KNOWN
        and occurred_at is not None
    ) or (
        occurrence_status
        in (
            RepairDetails.OccurrenceStatus.UNRECORDED,
            RepairDetails.OccurrenceStatus.UNKNOWN,
        )
        and occurred_at is None
    )
    if not occurrence_matches:
        raise InvalidRepairDetails(
            "Occurrence time must match the selected occurrence status."
        )
    if (
        occurred_at is not None
        and discovered_at is not None
        and occurred_at > discovered_at
    ):
        raise InvalidRepairDetails("Occurrence time cannot follow discovery time.")

    if production_impact not in RepairDetails.ProductionImpact.values:
        raise InvalidRepairDetails("Unknown production impact.")
    downtime_matches = (
        production_impact == RepairDetails.ProductionImpact.STOPPED
        and stopped_at is not None
        and recovered_at is not None
    ) or (
        production_impact
        in (
            RepairDetails.ProductionImpact.UNRECORDED,
            RepairDetails.ProductionImpact.NOT_STOPPED,
        )
        and stopped_at is None
        and recovered_at is None
    )
    if not downtime_matches:
        raise InvalidRepairDetails(
            "Stop and recovery times must match the production impact."
        )
    if (
        stopped_at is not None
        and recovered_at is not None
        and recovered_at < stopped_at
    ):
        raise InvalidRepairDetails("Recovery time cannot precede stop time.")

    if cause_status not in RepairDetails.CauseStatus.values:
        raise InvalidRepairDetails("Unknown cause status.")
    cause_matches = (
        cause_status == RepairDetails.CauseStatus.IDENTIFIED
        and bool(normalized_cause)
    ) or (
        cause_status
        in (
            RepairDetails.CauseStatus.UNRECORDED,
            RepairDetails.CauseStatus.PENDING_ANALYSIS,
        )
        and not normalized_cause
    )
    if not cause_matches:
        raise InvalidRepairDetails(
            "Failure cause must match the selected cause status."
        )

    if equipment_status not in RepairDetails.EquipmentStatus.values:
        raise InvalidRepairDetails("Unknown equipment status.")

    return {
        "discovered_at": discovered_at,
        "occurrence_status": occurrence_status,
        "occurred_at": occurred_at,
        "production_impact": production_impact,
        "stopped_at": stopped_at,
        "recovered_at": recovered_at,
        "repair_actions": normalized_actions,
        "treatment_result": normalized_result,
        "cause_status": cause_status,
        "failure_cause": normalized_cause,
        "equipment_status": equipment_status,
    }


def update_repair_details(
    *,
    work_order_id: UUID,
    expected_state_version: int,
    expected_details_version: int,
    discovered_at: datetime | None,
    occurrence_status: str,
    occurred_at: datetime | None,
    production_impact: str,
    stopped_at: datetime | None,
    recovered_at: datetime | None,
    repair_actions: str,
    treatment_result: str,
    cause_status: str,
    failure_cause: str,
    equipment_status: str,
) -> RepairDetails:
    with transaction.atomic():
        work_order = WorkOrder.objects.select_for_update().get(pk=work_order_id)
        if work_order.order_type != WorkOrder.OrderType.REPAIR:
            raise InvalidRepairDetails("Only repair work orders have repair details.")
        if work_order.status != WorkOrder.Status.IN_PROGRESS:
            raise InvalidRepairDetails(
                "Repair details may be edited only while work is in progress."
            )
        if work_order.state_version != expected_state_version:
            raise InvalidRepairDetails(
                "The work order changed after it was read; refresh and retry."
            )

        details = RepairDetails.objects.select_for_update().get(
            work_order=work_order
        )
        if details.details_version != expected_details_version:
            raise InvalidRepairDetails(
                "The repair details changed after they were read; refresh and retry."
            )

        classification = WorkOrderClassification.objects.select_for_update().get(
            work_order=work_order
        )

        values = _normalize_and_validate_values(
            discovered_at=discovered_at,
            occurrence_status=occurrence_status,
            occurred_at=occurred_at,
            production_impact=production_impact,
            stopped_at=stopped_at,
            recovered_at=recovered_at,
            repair_actions=repair_actions,
            treatment_result=treatment_result,
            cause_status=cause_status,
            failure_cause=failure_cause,
            equipment_status=equipment_status,
        )
        if (
            values["production_impact"] == RepairDetails.ProductionImpact.STOPPED
            and classification.event_classification
            == WorkOrderClassification.EventClassification.INSPECTION_RECTIFICATION
        ):
            raise InvalidRepairDetails(
                "Inspection rectification cannot record stopped production."
            )

        for field_name, value in values.items():
            setattr(details, field_name, value)
        details.details_version += 1
        details.save(
            update_fields={
                *values.keys(),
                "details_version",
                "updated_at",
            }
        )

    return details
