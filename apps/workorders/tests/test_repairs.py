from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import TestCase

from apps.assets.models import Asset
from apps.workorders.models import RepairDetails, WorkOrder, WorkOrderClassification
from apps.workorders.services.transitions import (
    create_work_order,
    transition_work_order,
)

try:
    from apps.workorders.services.repairs import (
        InvalidRepairDetails,
        update_repair_details,
    )
except ImportError:
    InvalidRepairDetails = None
    update_repair_details = None

try:
    from apps.workorders.services.classifications import (
        update_work_order_classification,
    )
except ImportError:
    update_work_order_classification = None


def asset_values(**overrides):
    values = {
        "asset_code": "Repair-Pump",
        "name": "Repair pump",
        "model": "RP-100",
        "location": "Room 2",
        "commissioning_year": 2024,
        "owner_name": "Li Wei",
    }
    values.update(overrides)
    return values


class RepairDetailsUpdateTests(TestCase):
    def setUp(self):
        self.assertIsNotNone(
            update_repair_details,
            "update_repair_details service is not implemented",
        )
        self.assertIsNotNone(
            InvalidRepairDetails,
            "InvalidRepairDetails is not implemented",
        )
        self.asset = Asset.objects.create(**asset_values())
        self.maintainer = get_user_model().objects.create_user(
            username="repair-maintainer"
        )
        self.work_order = create_work_order(
            asset=self.asset,
            order_type=WorkOrder.OrderType.REPAIR,
            actor=self.maintainer,
        )
        self.work_order = transition_work_order(
            work_order_id=self.work_order.pk,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.maintainer,
            expected_state_version=self.work_order.state_version,
        )
        self.details = self.work_order.repair_details

    def classify(self, event_classification):
        self.assertIsNotNone(
            update_work_order_classification,
            "update_work_order_classification service is not implemented",
        )
        classification = self.work_order.classification
        return update_work_order_classification(
            work_order_id=self.work_order.pk,
            expected_state_version=self.work_order.state_version,
            expected_classification_version=(
                classification.classification_version
            ),
            report_source=WorkOrderClassification.ReportSource.MANUAL_REPORT,
            reported_by=self.maintainer,
            reported_at=datetime(2026, 12, 2, 8, 0, tzinfo=UTC),
            observed_symptoms="abnormal vibration",
            event_classification=event_classification,
            exclusion_reason="",
            exclusion_note="",
            duplicate_primary_id=None,
            actor=self.maintainer,
            classified_at=datetime(2026, 12, 2, 9, 0, tzinfo=UTC),
        )

    def valid_values(self, **overrides):
        values = {
            "discovered_at": datetime(2026, 12, 2, 9, 0, tzinfo=UTC),
            "occurrence_status": RepairDetails.OccurrenceStatus.KNOWN,
            "occurred_at": datetime(2026, 12, 2, 8, 0, tzinfo=UTC),
            "production_impact": RepairDetails.ProductionImpact.STOPPED,
            "stopped_at": datetime(2026, 12, 2, 8, 30, tzinfo=UTC),
            "recovered_at": datetime(2026, 12, 2, 10, 0, tzinfo=UTC),
            "repair_actions": "replaced bearing",
            "treatment_result": "pump runs normally",
            "cause_status": RepairDetails.CauseStatus.IDENTIFIED,
            "failure_cause": "bearing wear",
            "equipment_status": RepairDetails.EquipmentStatus.RESTORED,
        }
        values.update(overrides)
        return values

    def update(self, *, work_order=None, details=None, **overrides):
        work_order = work_order or self.work_order
        details = details or self.details
        values = self.valid_values(**overrides)
        return update_repair_details(
            work_order_id=work_order.pk,
            expected_state_version=work_order.state_version,
            expected_details_version=details.details_version,
            **values,
        )

    def snapshot(self, work_order=None, details=None):
        work_order = work_order or self.work_order
        details = details or self.details
        work_order.refresh_from_db()
        details.refresh_from_db()
        return (
            work_order.status,
            work_order.state_version,
            details.details_version,
            details.discovered_at,
            details.occurrence_status,
            details.occurred_at,
            details.production_impact,
            details.stopped_at,
            details.recovered_at,
            details.repair_actions,
            details.treatment_result,
            details.cause_status,
            details.failure_cause,
            details.equipment_status,
            details.updated_at,
        )

    def assert_rejected_without_writes(
        self,
        *,
        expected_exception=None,
        work_order=None,
        details=None,
        expected_state_version=None,
        expected_details_version=None,
        **overrides,
    ):
        work_order = work_order or self.work_order
        details = details or self.details
        original = self.snapshot(work_order, details)
        values = self.valid_values(**overrides)

        with self.assertRaises(expected_exception or InvalidRepairDetails):
            update_repair_details(
                work_order_id=work_order.pk,
                expected_state_version=(
                    work_order.state_version
                    if expected_state_version is None
                    else expected_state_version
                ),
                expected_details_version=(
                    details.details_version
                    if expected_details_version is None
                    else expected_details_version
                ),
                **values,
            )

        self.assertEqual(self.snapshot(work_order, details), original)

    def test_update_accepts_known_occurrence_stopped_production_and_identified_cause(
        self,
    ):
        original_state_version = self.work_order.state_version

        result = self.update()

        result.refresh_from_db()
        self.work_order.refresh_from_db()
        expected = self.valid_values()
        for field_name, value in expected.items():
            self.assertEqual(getattr(result, field_name), value)
        self.assertEqual(result.pk, self.work_order.pk)
        self.assertEqual(result.details_version, 1)
        self.assertEqual(self.work_order.state_version, original_state_version)

    def test_update_accepts_unknown_occurrence_no_stop_and_pending_cause(self):
        result = self.update(
            occurrence_status=RepairDetails.OccurrenceStatus.UNKNOWN,
            occurred_at=None,
            production_impact=RepairDetails.ProductionImpact.NOT_STOPPED,
            stopped_at=None,
            recovered_at=None,
            cause_status=RepairDetails.CauseStatus.PENDING_ANALYSIS,
            failure_cause="",
            equipment_status=RepairDetails.EquipmentStatus.NOT_RESTORED,
        )

        result.refresh_from_db()
        self.assertEqual(
            result.occurrence_status,
            RepairDetails.OccurrenceStatus.UNKNOWN,
        )
        self.assertIsNone(result.occurred_at)
        self.assertEqual(
            result.production_impact,
            RepairDetails.ProductionImpact.NOT_STOPPED,
        )
        self.assertIsNone(result.stopped_at)
        self.assertIsNone(result.recovered_at)
        self.assertEqual(
            result.cause_status,
            RepairDetails.CauseStatus.PENDING_ANALYSIS,
        )
        self.assertEqual(result.failure_cause, "")
        self.assertEqual(
            result.equipment_status,
            RepairDetails.EquipmentStatus.NOT_RESTORED,
        )

    def test_update_trims_text_and_increments_only_details_version(self):
        state_version = self.work_order.state_version

        result = self.update(
            repair_actions="  replaced bearing  ",
            treatment_result="  pump runs normally  ",
            failure_cause="  bearing wear  ",
        )

        self.work_order.refresh_from_db()
        self.assertEqual(result.repair_actions, "replaced bearing")
        self.assertEqual(result.treatment_result, "pump runs normally")
        self.assertEqual(result.failure_cause, "bearing wear")
        self.assertEqual(result.details_version, 1)
        self.assertEqual(self.work_order.state_version, state_version)

    def test_update_rejects_whitespace_only_actions_and_results_without_erasing_content(
        self,
    ):
        self.details = self.update()

        for field_name in ("repair_actions", "treatment_result"):
            with self.subTest(field_name=field_name):
                self.assert_rejected_without_writes(
                    **{field_name: " \t "},
                )

    def test_update_rejects_naive_timestamps_with_domain_error_without_writes(
        self,
    ):
        naive_values = (
            {"discovered_at": datetime(2026, 12, 2, 9, 0)},
            {"occurred_at": datetime(2026, 12, 2, 8, 0)},
            {"stopped_at": datetime(2026, 12, 2, 8, 30)},
            {"recovered_at": datetime(2026, 12, 2, 10, 0)},
        )

        for overrides in naive_values:
            with self.subTest(field_name=next(iter(overrides))):
                self.assert_rejected_without_writes(**overrides)

    def test_update_returns_downtime_duration_for_stopped_production(self):
        result = self.update()

        self.assertEqual(result.downtime_duration, timedelta(hours=1, minutes=30))

    def test_update_rejects_unknown_enum_values_without_writes(self):
        for field_name in (
            "occurrence_status",
            "production_impact",
            "cause_status",
            "equipment_status",
        ):
            with self.subTest(field_name=field_name):
                self.assert_rejected_without_writes(**{field_name: "invalid"})

    def test_update_rejects_invalid_occurrence_combinations_without_writes(self):
        discovered_at = self.valid_values()["discovered_at"]
        occurred_at = self.valid_values()["occurred_at"]
        invalid_values = (
            (RepairDetails.OccurrenceStatus.KNOWN, None, discovered_at),
            (RepairDetails.OccurrenceStatus.UNKNOWN, occurred_at, discovered_at),
            (RepairDetails.OccurrenceStatus.UNRECORDED, occurred_at, discovered_at),
            (
                RepairDetails.OccurrenceStatus.KNOWN,
                discovered_at + timedelta(minutes=1),
                discovered_at,
            ),
        )

        for status, occurred, discovered in invalid_values:
            with self.subTest(status=status, occurred=occurred, discovered=discovered):
                self.assert_rejected_without_writes(
                    occurrence_status=status,
                    occurred_at=occurred,
                    discovered_at=discovered,
                )

    def test_update_rejects_invalid_downtime_combinations_without_writes(self):
        stopped_at = self.valid_values()["stopped_at"]
        recovered_at = self.valid_values()["recovered_at"]
        invalid_values = (
            (RepairDetails.ProductionImpact.STOPPED, None, None),
            (RepairDetails.ProductionImpact.STOPPED, stopped_at, None),
            (RepairDetails.ProductionImpact.STOPPED, None, recovered_at),
            (RepairDetails.ProductionImpact.NOT_STOPPED, stopped_at, recovered_at),
            (RepairDetails.ProductionImpact.UNRECORDED, stopped_at, recovered_at),
            (
                RepairDetails.ProductionImpact.STOPPED,
                recovered_at,
                stopped_at,
            ),
        )

        for impact, stopped, recovered in invalid_values:
            with self.subTest(impact=impact, stopped=stopped, recovered=recovered):
                self.assert_rejected_without_writes(
                    production_impact=impact,
                    stopped_at=stopped,
                    recovered_at=recovered,
                )

    def test_update_rejects_invalid_cause_combinations_without_writes(self):
        invalid_values = (
            (RepairDetails.CauseStatus.IDENTIFIED, ""),
            (RepairDetails.CauseStatus.IDENTIFIED, "   "),
            (RepairDetails.CauseStatus.PENDING_ANALYSIS, "bearing wear"),
            (RepairDetails.CauseStatus.UNRECORDED, "bearing wear"),
        )

        for status, cause in invalid_values:
            with self.subTest(status=status, cause=cause):
                self.assert_rejected_without_writes(
                    cause_status=status,
                    failure_cause=cause,
                )

    def test_update_rejects_non_repair_and_non_in_progress_orders(self):
        maintenance_order = create_work_order(
            asset=Asset.objects.create(
                **asset_values(asset_code="Maintenance-Pump")
            ),
            order_type=WorkOrder.OrderType.MAINTENANCE,
            actor=self.maintainer,
        )
        maintenance_order = transition_work_order(
            work_order_id=maintenance_order.pk,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.maintainer,
            expected_state_version=maintenance_order.state_version,
        )
        with self.assertRaises(InvalidRepairDetails):
            update_repair_details(
                work_order_id=maintenance_order.pk,
                expected_state_version=maintenance_order.state_version,
                expected_details_version=0,
                **self.valid_values(),
            )

        pending_order = create_work_order(
            asset=Asset.objects.create(**asset_values(asset_code="Pending-Pump")),
            order_type=WorkOrder.OrderType.REPAIR,
            actor=self.maintainer,
        )
        pending_details = pending_order.repair_details
        self.assert_rejected_without_writes(
            work_order=pending_order,
            details=pending_details,
        )

    def test_update_rejects_stale_state_and_details_versions_separately(self):
        self.assert_rejected_without_writes(
            expected_state_version=self.work_order.state_version - 1,
        )
        self.assert_rejected_without_writes(
            expected_details_version=self.details.details_version + 1,
        )

    def test_update_preserves_missing_order_and_missing_details_exceptions(self):
        with self.assertRaises(WorkOrder.DoesNotExist):
            update_repair_details(
                work_order_id=uuid4(),
                expected_state_version=0,
                expected_details_version=0,
                **self.valid_values(),
            )

        order_without_details = WorkOrder.objects.create(
            asset=Asset.objects.create(
                **asset_values(asset_code="Missing-Details-Pump")
            ),
            order_type=WorkOrder.OrderType.REPAIR,
            status=WorkOrder.Status.IN_PROGRESS,
        )
        with self.assertRaises(RepairDetails.DoesNotExist):
            update_repair_details(
                work_order_id=order_without_details.pk,
                expected_state_version=order_without_details.state_version,
                expected_details_version=0,
                **self.valid_values(),
            )

    def test_lookup_errors_precede_payload_validation(self):
        invalid_values = self.valid_values(failure_cause="   ")

        with self.assertRaises(WorkOrder.DoesNotExist):
            update_repair_details(
                work_order_id=uuid4(),
                expected_state_version=0,
                expected_details_version=0,
                **invalid_values,
            )

        order_without_details = WorkOrder.objects.create(
            asset=Asset.objects.create(
                **asset_values(asset_code="Invalid-Missing-Details-Pump")
            ),
            order_type=WorkOrder.OrderType.REPAIR,
            status=WorkOrder.Status.IN_PROGRESS,
        )
        with self.assertRaises(RepairDetails.DoesNotExist):
            update_repair_details(
                work_order_id=order_without_details.pk,
                expected_state_version=order_without_details.state_version,
                expected_details_version=0,
                **invalid_values,
            )

    def test_version_conflicts_precede_payload_validation_without_writes(self):
        original = self.snapshot()
        invalid_values = self.valid_values(failure_cause="   ")

        with self.assertRaisesRegex(InvalidRepairDetails, "work order changed"):
            update_repair_details(
                work_order_id=self.work_order.pk,
                expected_state_version=self.work_order.state_version - 1,
                expected_details_version=self.details.details_version,
                **invalid_values,
            )
        self.assertEqual(self.snapshot(), original)

        with self.assertRaisesRegex(InvalidRepairDetails, "repair details changed"):
            update_repair_details(
                work_order_id=self.work_order.pk,
                expected_state_version=self.work_order.state_version,
                expected_details_version=self.details.details_version + 1,
                **invalid_values,
            )
        self.assertEqual(self.snapshot(), original)

    def test_save_failure_rolls_back_every_detail_field_and_version(self):
        original = self.snapshot()

        with patch(
            "apps.workorders.services.repairs.RepairDetails.save",
            side_effect=IntegrityError("forced details save failure"),
        ):
            with self.assertRaises(IntegrityError):
                self.update()

        self.assertEqual(self.snapshot(), original)

    def test_stopped_details_rejected_when_repair_is_classified_rectification(self):
        self.classify(
            WorkOrderClassification.EventClassification.INSPECTION_RECTIFICATION
        )

        self.assert_rejected_without_writes()

    def test_not_stopped_details_remain_allowed_for_rectification(self):
        self.classify(
            WorkOrderClassification.EventClassification.INSPECTION_RECTIFICATION
        )

        result = self.update(
            production_impact=RepairDetails.ProductionImpact.NOT_STOPPED,
            stopped_at=None,
            recovered_at=None,
        )

        self.assertEqual(
            result.production_impact,
            RepairDetails.ProductionImpact.NOT_STOPPED,
        )

    def test_stopped_details_remain_allowed_for_valid_failure_or_unclassified(self):
        unclassified = self.update()
        self.assertEqual(
            unclassified.production_impact,
            RepairDetails.ProductionImpact.STOPPED,
        )

        second_order = create_work_order(
            asset=Asset.objects.create(
                **asset_values(asset_code="Valid-Failure-Pump")
            ),
            order_type=WorkOrder.OrderType.REPAIR,
            actor=self.maintainer,
        )
        second_order = transition_work_order(
            work_order_id=second_order.pk,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.maintainer,
            expected_state_version=second_order.state_version,
        )
        self.work_order = second_order
        self.details = second_order.repair_details
        self.classify(WorkOrderClassification.EventClassification.VALID_FAILURE)

        valid_failure = self.update()
        self.assertEqual(
            valid_failure.production_impact,
            RepairDetails.ProductionImpact.STOPPED,
        )

    def test_consistency_failure_rolls_back_details_and_version(self):
        self.classify(
            WorkOrderClassification.EventClassification.INSPECTION_RECTIFICATION
        )
        original = self.snapshot()

        with self.assertRaises(InvalidRepairDetails):
            self.update()

        self.assertEqual(self.snapshot(), original)
