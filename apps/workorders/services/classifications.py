from datetime import datetime
from uuid import UUID

from django.contrib.auth.base_user import AbstractBaseUser
from django.db import transaction
from django.utils import timezone

from apps.workorders.models import (
    RepairDetails,
    WorkOrder,
    WorkOrderClassification,
)


class InvalidWorkOrderClassification(ValueError):
    """Raised when report facts or final classification are inconsistent."""


INCLUDED_CLASSIFICATIONS = frozenset(
    {
        WorkOrderClassification.EventClassification.VALID_FAILURE,
        WorkOrderClassification.EventClassification.INSPECTION_RECTIFICATION,
    }
)


def _normalize_uuid(value: UUID | str | None) -> UUID | None:
    if value is None:
        return None
    try:
        return value if isinstance(value, UUID) else UUID(str(value))
    except (TypeError, ValueError) as error:
        raise InvalidWorkOrderClassification(
            "Duplicate primary must be a valid work-order UUID."
        ) from error


def _is_complete_included_classification(
    classification: WorkOrderClassification,
) -> bool:
    return bool(
        classification.report_source
        and classification.reported_by_id is not None
        and classification.reported_at is not None
        and classification.observed_symptoms.strip()
        and classification.event_classification in INCLUDED_CLASSIFICATIONS
        and classification.classified_by_id is not None
        and classification.classified_at is not None
    )


def _validate_type_and_impact(
    *,
    work_order: WorkOrder,
    details: RepairDetails | None,
    event_classification: str,
) -> None:
    if (
        event_classification
        == WorkOrderClassification.EventClassification.VALID_FAILURE
        and work_order.order_type != WorkOrder.OrderType.REPAIR
    ):
        raise InvalidWorkOrderClassification(
            "Only repair work orders may be classified as valid failures."
        )
    if (
        event_classification
        == WorkOrderClassification.EventClassification.INSPECTION_RECTIFICATION
        and details is not None
        and details.production_impact == RepairDetails.ProductionImpact.STOPPED
    ):
        raise InvalidWorkOrderClassification(
            "Stopped-production repairs cannot be inspection rectifications."
        )


def _normalize_and_validate_values(
    *,
    report_source: str,
    reported_by: AbstractBaseUser | None,
    reported_at: datetime | None,
    observed_symptoms: str,
    event_classification: str,
    exclusion_reason: str,
    exclusion_note: str,
    duplicate_primary_id: UUID | None,
    actor: AbstractBaseUser | None,
    classified_at: datetime | None,
) -> dict[str, object]:
    raw_symptoms = observed_symptoms or ""
    raw_note = exclusion_note or ""
    normalized_symptoms = raw_symptoms.strip()
    normalized_note = raw_note.strip()
    normalized_reason = exclusion_reason or ""

    if raw_symptoms and not normalized_symptoms:
        raise InvalidWorkOrderClassification(
            "Observed symptoms cannot contain only whitespace."
        )
    if raw_note and not normalized_note:
        raise InvalidWorkOrderClassification(
            "Exclusion note cannot contain only whitespace."
        )
    for field_name, value in (
        ("reported_at", reported_at),
        ("classified_at", classified_at),
    ):
        if value is not None and timezone.is_naive(value):
            raise InvalidWorkOrderClassification(
                f"{field_name} must include timezone information."
            )

    if report_source not in WorkOrderClassification.ReportSource.values:
        raise InvalidWorkOrderClassification("Unknown report source.")
    if (
        event_classification
        not in WorkOrderClassification.EventClassification.values
    ):
        raise InvalidWorkOrderClassification("Unknown event classification.")
    if exclusion_reason not in WorkOrderClassification.ExclusionReason.values:
        raise InvalidWorkOrderClassification("Unknown exclusion reason.")

    classified_by = actor
    effective_classified_at = classified_at
    if (
        event_classification
        == WorkOrderClassification.EventClassification.UNCLASSIFIED
    ):
        if actor is not None or classified_at is not None:
            raise InvalidWorkOrderClassification(
                "Unclassified records cannot have classifier fields."
            )
        if normalized_reason or normalized_note or duplicate_primary_id is not None:
            raise InvalidWorkOrderClassification(
                "Unclassified records cannot have exclusion fields."
            )
    else:
        if actor is None:
            raise InvalidWorkOrderClassification(
                "A classification actor is required."
            )
        effective_classified_at = classified_at or timezone.now()

        if event_classification in INCLUDED_CLASSIFICATIONS:
            if normalized_reason or normalized_note or duplicate_primary_id is not None:
                raise InvalidWorkOrderClassification(
                    "Included classifications cannot have exclusion fields."
                )
        elif (
            event_classification
            == WorkOrderClassification.EventClassification.EXCLUDED
        ):
            if not normalized_reason:
                raise InvalidWorkOrderClassification(
                    "Excluded classifications require a reason."
                )
            if (
                normalized_reason
                == WorkOrderClassification.ExclusionReason.DUPLICATE
            ) != (duplicate_primary_id is not None):
                raise InvalidWorkOrderClassification(
                    "Duplicate exclusion must match its primary work order."
                )
            if normalized_reason == WorkOrderClassification.ExclusionReason.OTHER:
                if not normalized_note:
                    raise InvalidWorkOrderClassification(
                        "Other exclusion requires a note."
                    )
            elif normalized_note:
                raise InvalidWorkOrderClassification(
                    "Only other exclusion may have an exclusion note."
                )

    return {
        "report_source": report_source,
        "reported_by": reported_by,
        "reported_at": reported_at,
        "observed_symptoms": normalized_symptoms,
        "event_classification": event_classification,
        "exclusion_reason": normalized_reason,
        "exclusion_note": normalized_note,
        "duplicate_primary_id": duplicate_primary_id,
        "classified_by": classified_by,
        "classified_at": effective_classified_at,
    }


def _validate_classification_for_included_transition(
    *,
    work_order: WorkOrder,
    classification: WorkOrderClassification,
    details: RepairDetails | None,
) -> None:
    _normalize_and_validate_values(
        report_source=classification.report_source,
        reported_by=classification.reported_by,
        reported_at=classification.reported_at,
        observed_symptoms=classification.observed_symptoms,
        event_classification=classification.event_classification,
        exclusion_reason=classification.exclusion_reason,
        exclusion_note=classification.exclusion_note,
        duplicate_primary_id=classification.duplicate_primary_id,
        actor=classification.classified_by,
        classified_at=classification.classified_at,
    )
    if not _is_complete_included_classification(classification):
        raise InvalidWorkOrderClassification(
            "Complete report facts and an included classification are required."
        )
    _validate_type_and_impact(
        work_order=work_order,
        details=details,
        event_classification=classification.event_classification,
    )


def _validate_classification_for_withdrawal(
    classification: WorkOrderClassification,
) -> None:
    _normalize_and_validate_values(
        report_source=classification.report_source,
        reported_by=classification.reported_by,
        reported_at=classification.reported_at,
        observed_symptoms=classification.observed_symptoms,
        event_classification=classification.event_classification,
        exclusion_reason=classification.exclusion_reason,
        exclusion_note=classification.exclusion_note,
        duplicate_primary_id=classification.duplicate_primary_id,
        actor=classification.classified_by,
        classified_at=classification.classified_at,
    )
    if not (
        classification.report_source
        and classification.reported_by_id is not None
        and classification.reported_at is not None
        and classification.observed_symptoms.strip()
        and classification.event_classification
        == WorkOrderClassification.EventClassification.EXCLUDED
        and classification.classified_by_id is not None
        and classification.classified_at is not None
    ):
        raise InvalidWorkOrderClassification(
            "Complete report facts and an excluded classification are required."
        )


def update_work_order_classification(
    *,
    work_order_id: UUID,
    expected_state_version: int,
    expected_classification_version: int,
    report_source: str,
    reported_by: AbstractBaseUser | None,
    reported_at: datetime | None,
    observed_symptoms: str,
    event_classification: str,
    exclusion_reason: str = "",
    exclusion_note: str = "",
    duplicate_primary_id: UUID | None = None,
    actor: AbstractBaseUser | None,
    classified_at: datetime | None = None,
) -> WorkOrderClassification:
    normalized_primary_id = _normalize_uuid(duplicate_primary_id)
    current_id = _normalize_uuid(work_order_id)
    participating_ids = sorted(
        {item for item in (current_id, normalized_primary_id) if item is not None},
        key=str,
    )

    with transaction.atomic():
        work_orders = {
            work_order.pk: work_order
            for work_order in WorkOrder.objects.select_for_update()
            .filter(pk__in=participating_ids)
            .order_by("pk")
        }
        try:
            work_order = work_orders[current_id]
        except KeyError as error:
            raise WorkOrder.DoesNotExist from error

        if work_order.order_type not in (
            WorkOrder.OrderType.REPAIR,
            WorkOrder.OrderType.RECTIFICATION,
        ):
            raise InvalidWorkOrderClassification(
                "Only repair or rectification work orders may be classified."
            )
        if work_order.status not in (
            WorkOrder.Status.PENDING,
            WorkOrder.Status.IN_PROGRESS,
        ):
            raise InvalidWorkOrderClassification(
                "Classification may be edited only before acceptance."
            )
        if work_order.state_version != expected_state_version:
            raise InvalidWorkOrderClassification(
                "The work order changed after it was read; refresh and retry."
            )

        details = None
        if work_order.order_type == WorkOrder.OrderType.REPAIR:
            details = RepairDetails.objects.select_for_update().get(
                work_order=work_order
            )

        classifications = {
            classification.work_order_id: classification
            for classification in WorkOrderClassification.objects.select_for_update()
            .filter(work_order_id__in=participating_ids)
            .order_by("work_order_id")
        }
        try:
            classification = classifications[current_id]
        except KeyError as error:
            raise WorkOrderClassification.DoesNotExist from error
        if classification.classification_version != expected_classification_version:
            raise InvalidWorkOrderClassification(
                "The classification changed after it was read; refresh and retry."
            )

        values = _normalize_and_validate_values(
            report_source=report_source,
            reported_by=reported_by,
            reported_at=reported_at,
            observed_symptoms=observed_symptoms,
            event_classification=event_classification,
            exclusion_reason=exclusion_reason,
            exclusion_note=exclusion_note,
            duplicate_primary_id=normalized_primary_id,
            actor=actor,
            classified_at=classified_at,
        )
        _validate_type_and_impact(
            work_order=work_order,
            details=details,
            event_classification=event_classification,
        )

        if normalized_primary_id is not None:
            if normalized_primary_id == current_id:
                raise InvalidWorkOrderClassification(
                    "A duplicate report cannot reference itself."
                )
            try:
                primary_order = work_orders[normalized_primary_id]
                primary_classification = classifications[normalized_primary_id]
            except KeyError as error:
                raise InvalidWorkOrderClassification(
                    "Duplicate primary work order is missing."
                ) from error
            if primary_order.asset_id != work_order.asset_id:
                raise InvalidWorkOrderClassification(
                    "Duplicate primary must belong to the same asset."
                )
            if primary_order.order_type not in (
                WorkOrder.OrderType.REPAIR,
                WorkOrder.OrderType.RECTIFICATION,
            ) or not _is_complete_included_classification(primary_classification):
                raise InvalidWorkOrderClassification(
                    "Duplicate primary must have a complete included classification."
                )

        if WorkOrderClassification.objects.filter(
            duplicate_primary_id=current_id
        ).exists():
            proposed_included_complete = bool(
                values["report_source"]
                and values["reported_by"] is not None
                and values["reported_at"] is not None
                and str(values["observed_symptoms"]).strip()
                and values["event_classification"] in INCLUDED_CLASSIFICATIONS
                and values["classified_by"] is not None
                and values["classified_at"] is not None
            )
            if not proposed_included_complete:
                raise InvalidWorkOrderClassification(
                    "A referenced primary must remain complete and included."
                )

        for field_name, value in values.items():
            setattr(classification, field_name, value)
        classification.classification_version += 1
        classification.save(
            update_fields={
                *values.keys(),
                "classification_version",
                "updated_at",
            }
        )

    return classification
