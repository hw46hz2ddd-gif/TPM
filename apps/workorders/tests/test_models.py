import uuid
from datetime import UTC, datetime, timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.utils import timezone

from apps.assets.models import Asset
from apps.workorders.models import WorkOrder, WorkOrderStateEvent

try:
    from apps.workorders.models import RepairDetails
except ImportError:
    RepairDetails = None

try:
    from apps.workorders.models import WorkOrderClassification
except ImportError:
    WorkOrderClassification = None


def asset_values(**overrides):
    values = {
        "asset_code": "Pump-A",
        "name": "Cooling pump",
        "model": "CP-100",
        "location": "Room 1",
        "commissioning_year": 2024,
        "owner_name": "Li Wei",
    }
    values.update(overrides)
    return values


class WorkOrderModelTests(TestCase):
    def setUp(self):
        self.assertIsNotNone(WorkOrder, "WorkOrder model is not implemented")
        self.asset = Asset.objects.create(**asset_values())
        self.user = get_user_model().objects.create_user(username="foreman")

    def test_work_order_defaults_to_pending_with_uuid_and_timestamps(self):
        work_order = WorkOrder.objects.create(
            asset=self.asset,
            order_type=WorkOrder.OrderType.MAINTENANCE,
        )

        self.assertIsInstance(work_order.pk, uuid.UUID)
        self.assertEqual(work_order.status, "pending")
        self.assertEqual(work_order.state_version, 0)
        self.assertIsNotNone(work_order.created_at)
        self.assertIsNotNone(work_order.updated_at)

    def test_work_order_exposes_exact_order_type_and_status_values(self):
        self.assertEqual(
            list(WorkOrder.OrderType.values),
            ["maintenance", "repair", "rectification"],
        )
        self.assertEqual(
            list(WorkOrder.Status.values),
            ["pending", "in_progress", "awaiting_acceptance", "closed", "withdrawn"],
        )

    def test_work_order_rejects_unknown_order_type_or_status(self):
        invalid_values = (
            {"order_type": "unknown", "status": WorkOrder.Status.PENDING},
            {"order_type": WorkOrder.OrderType.REPAIR, "status": "unknown"},
        )

        for values in invalid_values:
            with self.subTest(values=values):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        WorkOrder.objects.create(asset=self.asset, **values)

    def test_work_order_protects_asset_from_deletion(self):
        WorkOrder.objects.create(
            asset=self.asset,
            order_type=WorkOrder.OrderType.MAINTENANCE,
        )

        with self.assertRaises(ProtectedError):
            self.asset.delete()

    def test_awaiting_acceptance_and_closed_require_execution_completion(self):
        for status, acceptance in (
            (WorkOrder.Status.AWAITING_ACCEPTANCE, {}),
            (
                WorkOrder.Status.CLOSED,
                {"accepted_by": self.user, "accepted_at": timezone.now()},
            ),
        ):
            with self.subTest(status=status):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        WorkOrder.objects.create(
                            asset=self.asset,
                            order_type=WorkOrder.OrderType.REPAIR,
                            status=status,
                            **acceptance,
                        )

    def test_closed_requires_acceptance_actor_and_time_together(self):
        completed_at = timezone.now()
        invalid_acceptance = (
            {},
            {"accepted_by": self.user},
            {"accepted_at": completed_at},
        )

        for acceptance in invalid_acceptance:
            with self.subTest(acceptance=acceptance):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        WorkOrder.objects.create(
                            asset=self.asset,
                            order_type=WorkOrder.OrderType.REPAIR,
                            status=WorkOrder.Status.CLOSED,
                            execution_completed_at=completed_at,
                            **acceptance,
                        )

    def test_non_closed_states_reject_acceptance_actor_or_time(self):
        completed_at = timezone.now()

        for status in (
            WorkOrder.Status.PENDING,
            WorkOrder.Status.IN_PROGRESS,
            WorkOrder.Status.AWAITING_ACCEPTANCE,
            WorkOrder.Status.WITHDRAWN,
        ):
            with self.subTest(status=status):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        WorkOrder.objects.create(
                            asset=self.asset,
                            order_type=WorkOrder.OrderType.MAINTENANCE,
                            status=status,
                            execution_completed_at=(
                                completed_at
                                if status == WorkOrder.Status.AWAITING_ACCEPTANCE
                                else None
                            ),
                            accepted_by=self.user,
                            accepted_at=completed_at,
                        )


class RepairDetailsModelTests(TestCase):
    def setUp(self):
        self.assertIsNotNone(
            RepairDetails,
            "RepairDetails model is not implemented",
        )
        self.asset = Asset.objects.create(**asset_values())
        self.user = get_user_model().objects.create_user(username="repair-foreman")
        self.work_order = WorkOrder.objects.create(
            asset=self.asset,
            order_type=WorkOrder.OrderType.REPAIR,
        )

    def test_repair_details_exposes_exact_choice_values_and_defaults(self):
        details = RepairDetails.objects.create(work_order=self.work_order)

        self.assertEqual(
            list(RepairDetails.OccurrenceStatus.values),
            ["", "known", "unknown"],
        )
        self.assertEqual(
            list(RepairDetails.ProductionImpact.values),
            ["", "not_stopped", "stopped"],
        )
        self.assertEqual(
            list(RepairDetails.CauseStatus.values),
            ["", "identified", "pending_analysis"],
        )
        self.assertEqual(
            list(RepairDetails.EquipmentStatus.values),
            ["", "restored", "not_restored"],
        )
        self.assertEqual(details.details_version, 0)
        self.assertIsNone(details.discovered_at)
        self.assertEqual(details.occurrence_status, "")
        self.assertIsNone(details.occurred_at)
        self.assertEqual(details.production_impact, "")
        self.assertIsNone(details.stopped_at)
        self.assertIsNone(details.recovered_at)
        self.assertEqual(details.repair_actions, "")
        self.assertEqual(details.treatment_result, "")
        self.assertEqual(details.cause_status, "")
        self.assertEqual(details.failure_cause, "")
        self.assertEqual(details.equipment_status, "")
        self.assertIsNotNone(details.created_at)
        self.assertIsNotNone(details.updated_at)
        self.assertIsNone(details.downtime_duration)
        self.assertFalse(details.needs_cause_follow_up)
        self.assertEqual(
            {constraint.name for constraint in RepairDetails._meta.constraints},
            {
                "workorders_repair_occurrence_status_valid",
                "workorders_repair_occurrence_time_matches_status",
                "workorders_repair_occurrence_not_after_discovery",
                "workorders_repair_production_impact_valid",
                "workorders_repair_downtime_matches_impact",
                "workorders_repair_recovery_not_before_stop",
                "workorders_repair_cause_status_valid",
                "workorders_repair_cause_matches_status",
                "workorders_repair_equipment_status_valid",
            },
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                RepairDetails.objects.create(
                    work_order=WorkOrder.objects.create(
                        asset=self.asset,
                        order_type=WorkOrder.OrderType.REPAIR,
                    ),
                    equipment_status="unknown",
                )

    def test_occurrence_status_requires_matching_timestamp(self):
        occurred_at = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
        invalid_values = (
            (RepairDetails.OccurrenceStatus.KNOWN, None),
            (RepairDetails.OccurrenceStatus.UNKNOWN, occurred_at),
            (RepairDetails.OccurrenceStatus.UNRECORDED, occurred_at),
            ("invalid", None),
        )

        for index, (status, timestamp) in enumerate(invalid_values, start=1):
            with self.subTest(status=status, timestamp=timestamp):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        RepairDetails.objects.create(
                            work_order=WorkOrder.objects.create(
                                asset=self.asset,
                                order_type=WorkOrder.OrderType.REPAIR,
                                id=uuid.UUID(int=index),
                            ),
                            occurrence_status=status,
                            occurred_at=timestamp,
                        )

    def test_occurrence_cannot_follow_discovery(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                RepairDetails.objects.create(
                    work_order=self.work_order,
                    occurrence_status=RepairDetails.OccurrenceStatus.KNOWN,
                    occurred_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
                    discovered_at=datetime(2026, 12, 1, 8, 0, tzinfo=UTC),
                )

    def test_production_impact_requires_matching_downtime_fields(self):
        stopped_at = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
        recovered_at = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
        invalid_values = (
            (RepairDetails.ProductionImpact.STOPPED, None, None),
            (RepairDetails.ProductionImpact.STOPPED, stopped_at, None),
            (RepairDetails.ProductionImpact.STOPPED, None, recovered_at),
            (RepairDetails.ProductionImpact.NOT_STOPPED, stopped_at, recovered_at),
            (RepairDetails.ProductionImpact.UNRECORDED, stopped_at, recovered_at),
            ("invalid", None, None),
        )

        for index, (impact, stopped, recovered) in enumerate(invalid_values, start=10):
            with self.subTest(impact=impact, stopped=stopped, recovered=recovered):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        RepairDetails.objects.create(
                            work_order=WorkOrder.objects.create(
                                asset=self.asset,
                                order_type=WorkOrder.OrderType.REPAIR,
                                id=uuid.UUID(int=index),
                            ),
                            production_impact=impact,
                            stopped_at=stopped,
                            recovered_at=recovered,
                        )

    def test_recovery_cannot_precede_stop(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                RepairDetails.objects.create(
                    work_order=self.work_order,
                    production_impact=RepairDetails.ProductionImpact.STOPPED,
                    stopped_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
                    recovered_at=datetime(2026, 12, 1, 8, 0, tzinfo=UTC),
                )

    def test_identified_cause_requires_text_and_other_statuses_reject_it(self):
        invalid_values = (
            (RepairDetails.CauseStatus.IDENTIFIED, ""),
            (RepairDetails.CauseStatus.PENDING_ANALYSIS, "bearing wear"),
            (RepairDetails.CauseStatus.UNRECORDED, "bearing wear"),
            ("invalid", ""),
        )

        for index, (status, cause) in enumerate(invalid_values, start=20):
            with self.subTest(status=status, cause=cause):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        RepairDetails.objects.create(
                            work_order=WorkOrder.objects.create(
                                asset=self.asset,
                                order_type=WorkOrder.OrderType.REPAIR,
                                id=uuid.UUID(int=index),
                            ),
                            cause_status=status,
                            failure_cause=cause,
                        )

    def test_downtime_duration_and_follow_up_properties(self):
        stopped_at = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
        details = RepairDetails.objects.create(
            work_order=self.work_order,
            production_impact=RepairDetails.ProductionImpact.STOPPED,
            stopped_at=stopped_at,
            recovered_at=stopped_at + timedelta(hours=2),
            cause_status=RepairDetails.CauseStatus.PENDING_ANALYSIS,
        )

        self.assertEqual(details.downtime_duration, timedelta(hours=2))
        self.assertFalse(details.needs_cause_follow_up)

        closed_at = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
        self.work_order.status = WorkOrder.Status.CLOSED
        self.work_order.execution_completed_at = closed_at
        self.work_order.accepted_by = self.user
        self.work_order.accepted_at = closed_at
        self.work_order.save(
            update_fields=(
                "status",
                "execution_completed_at",
                "accepted_by",
                "accepted_at",
                "updated_at",
            )
        )

        self.assertTrue(details.needs_cause_follow_up)


class WorkOrderClassificationModelTests(TestCase):
    def setUp(self):
        self.assertIsNotNone(
            WorkOrderClassification,
            "WorkOrderClassification model is not implemented",
        )
        self.asset = Asset.objects.create(**asset_values())
        self.reporter = get_user_model().objects.create_user(username="reporter")
        self.classifier = get_user_model().objects.create_user(username="classifier")
        self.reported_at = datetime(2026, 12, 2, 8, 0, tzinfo=UTC)
        self.classified_at = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)

    def create_order(self, *, order_type=WorkOrder.OrderType.REPAIR):
        return WorkOrder.objects.create(asset=self.asset, order_type=order_type)

    def included_values(self, **overrides):
        values = {
            "report_source": "manual_report",
            "reported_by": self.reporter,
            "reported_at": self.reported_at,
            "observed_symptoms": "abnormal vibration",
            "event_classification": "valid_failure",
            "classified_by": self.classifier,
            "classified_at": self.classified_at,
        }
        values.update(overrides)
        return values

    def excluded_values(self, **overrides):
        values = self.included_values(
            event_classification="excluded",
            exclusion_reason="no_fault_reproduced",
        )
        values.update(overrides)
        return values

    def test_classification_exposes_exact_choice_values_defaults_and_properties(self):
        classification = WorkOrderClassification.objects.create(
            work_order=self.create_order()
        )

        self.assertEqual(
            list(WorkOrderClassification.ReportSource.values),
            ["", "manual_report", "inspection_finding"],
        )
        self.assertEqual(
            list(WorkOrderClassification.EventClassification.values),
            ["", "valid_failure", "inspection_rectification", "excluded"],
        )
        self.assertEqual(
            list(WorkOrderClassification.ExclusionReason.values),
            [
                "",
                "duplicate",
                "no_fault_reproduced",
                "data_entry_error",
                "reporter_withdrew",
                "request_canceled",
                "other",
            ],
        )
        self.assertEqual(classification.classification_version, 0)
        self.assertEqual(classification.report_source, "")
        self.assertIsNone(classification.reported_by)
        self.assertIsNone(classification.reported_at)
        self.assertEqual(classification.observed_symptoms, "")
        self.assertEqual(classification.event_classification, "")
        self.assertEqual(classification.exclusion_reason, "")
        self.assertEqual(classification.exclusion_note, "")
        self.assertIsNone(classification.duplicate_primary)
        self.assertIsNone(classification.classified_by)
        self.assertIsNone(classification.classified_at)
        self.assertFalse(classification.is_valid_failure)
        self.assertFalse(classification.is_inspection_rectification)
        self.assertFalse(classification.is_excluded)
        self.assertEqual(
            {constraint.name for constraint in WorkOrderClassification._meta.constraints},
            {
                "workorders_classification_report_source_valid",
                "workorders_classification_event_type_valid",
                "workorders_classification_exclusion_reason_valid",
                "workorders_classification_fields_match_event_type",
                "workorders_classification_duplicate_matches_reason",
                "workorders_classification_note_matches_reason",
                "workorders_classification_not_self_duplicate",
            },
        )

        variants = (
            ("valid_failure", (True, False, False)),
            ("inspection_rectification", (False, True, False)),
            ("excluded", (False, False, True)),
        )
        for index, (event_type, expected) in enumerate(variants, start=100):
            with self.subTest(event_type=event_type):
                values = self.included_values(event_classification=event_type)
                if event_type == "excluded":
                    values["exclusion_reason"] = "data_entry_error"
                item = WorkOrderClassification.objects.create(
                    work_order=WorkOrder.objects.create(
                        id=uuid.UUID(int=index),
                        asset=self.asset,
                        order_type=WorkOrder.OrderType.REPAIR,
                    ),
                    **values,
                )
                self.assertEqual(
                    (
                        item.is_valid_failure,
                        item.is_inspection_rectification,
                        item.is_excluded,
                    ),
                    expected,
                )

    def test_unclassified_record_rejects_exclusion_or_classifier_fields(self):
        invalid_values = (
            {"exclusion_reason": "data_entry_error"},
            {"classified_by": self.classifier, "classified_at": self.classified_at},
        )

        for values in invalid_values:
            with self.subTest(values=values):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        WorkOrderClassification.objects.create(
                            work_order=self.create_order(),
                            **values,
                        )

    def test_included_classification_requires_classifier_and_rejects_exclusion_fields(self):
        invalid_values = (
            {
                "event_classification": "valid_failure",
            },
            {
                "event_classification": "valid_failure",
                "classified_by": self.classifier,
                "classified_at": self.classified_at,
                "exclusion_reason": "data_entry_error",
            },
        )

        for values in invalid_values:
            with self.subTest(values=values):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        WorkOrderClassification.objects.create(
                            work_order=self.create_order(),
                            **values,
                        )

    def test_excluded_classification_requires_reason_and_classifier(self):
        invalid_values = (
            {"event_classification": "excluded"},
            {
                "event_classification": "excluded",
                "exclusion_reason": "data_entry_error",
            },
        )

        for values in invalid_values:
            with self.subTest(values=values):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        WorkOrderClassification.objects.create(
                            work_order=self.create_order(),
                            **values,
                        )

    def test_duplicate_reason_requires_primary_and_other_reasons_reject_it(self):
        primary = self.create_order()
        WorkOrderClassification.objects.create(
            work_order=primary,
            **self.included_values(),
        )
        invalid_values = (
            self.excluded_values(exclusion_reason="duplicate"),
            self.excluded_values(
                exclusion_reason="no_fault_reproduced",
                duplicate_primary=primary,
            ),
        )

        for values in invalid_values:
            with self.subTest(values=values):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        WorkOrderClassification.objects.create(
                            work_order=self.create_order(),
                            **values,
                        )

    def test_other_reason_requires_note_and_other_reasons_reject_it(self):
        invalid_values = (
            self.excluded_values(exclusion_reason="other", exclusion_note=""),
            self.excluded_values(
                exclusion_reason="data_entry_error",
                exclusion_note="operator note",
            ),
        )

        for values in invalid_values:
            with self.subTest(values=values):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        WorkOrderClassification.objects.create(
                            work_order=self.create_order(),
                            **values,
                        )

    def test_duplicate_primary_cannot_reference_self(self):
        work_order = self.create_order()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                WorkOrderClassification.objects.create(
                    work_order=work_order,
                    **self.excluded_values(
                        exclusion_reason="duplicate",
                        duplicate_primary=work_order,
                    ),
                )

    def test_classification_protects_reporter_classifier_and_primary(self):
        primary = self.create_order()
        WorkOrderClassification.objects.create(
            work_order=primary,
            **self.included_values(),
        )
        duplicate = WorkOrderClassification.objects.create(
            work_order=self.create_order(),
            **self.excluded_values(
                exclusion_reason="duplicate",
                duplicate_primary=primary,
            ),
        )

        with self.assertRaises(ProtectedError):
            self.reporter.delete()
        with self.assertRaises(ProtectedError):
            self.classifier.delete()
        with self.assertRaises(ProtectedError):
            primary.delete()

        self.assertEqual(duplicate.duplicate_primary, primary)

class WorkOrderStateEventModelTests(TestCase):
    def setUp(self):
        self.assertIsNotNone(
            WorkOrderStateEvent,
            "WorkOrderStateEvent model is not implemented",
        )
        self.asset = Asset.objects.create(**asset_values())
        self.user = get_user_model().objects.create_user(username="maintainer")
        self.work_order = WorkOrder.objects.create(
            asset=self.asset,
            order_type=WorkOrder.OrderType.RECTIFICATION,
        )

    def test_state_event_rejects_unknown_or_disallowed_edges(self):
        invalid_edges = (
            (WorkOrder.Status.PENDING, WorkOrder.Status.CLOSED),
            (WorkOrder.Status.PENDING, "unknown"),
            ("unknown", WorkOrder.Status.IN_PROGRESS),
        )

        for from_status, to_status in invalid_edges:
            with self.subTest(from_status=from_status, to_status=to_status):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        WorkOrderStateEvent.objects.create(
                            work_order=self.work_order,
                            from_status=from_status,
                            to_status=to_status,
                            actor=self.user,
                            occurred_at=timezone.now(),
                        )

    def test_state_event_requires_reason_for_return_and_withdrawal(self):
        reason_required_edges = (
            (WorkOrder.Status.PENDING, WorkOrder.Status.WITHDRAWN),
            (WorkOrder.Status.IN_PROGRESS, WorkOrder.Status.WITHDRAWN),
            (WorkOrder.Status.AWAITING_ACCEPTANCE, WorkOrder.Status.IN_PROGRESS),
        )

        for from_status, to_status in reason_required_edges:
            for reason in ("", "   "):
                with self.subTest(
                    from_status=from_status,
                    to_status=to_status,
                    reason=reason,
                ):
                    with self.assertRaises(IntegrityError):
                        with transaction.atomic():
                            WorkOrderStateEvent.objects.create(
                                work_order=self.work_order,
                                from_status=from_status,
                                to_status=to_status,
                                actor=self.user,
                                reason=reason,
                                occurred_at=timezone.now(),
                            )

        event = WorkOrderStateEvent.objects.create(
            work_order=self.work_order,
            from_status=WorkOrder.Status.PENDING,
            to_status=WorkOrder.Status.WITHDRAWN,
            actor=self.user,
            reason="  duplicate request  ",
            occurred_at=timezone.now(),
        )
        self.assertEqual(event.reason, "duplicate request")

    def test_state_event_requires_actor_for_non_creation_events(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                WorkOrderStateEvent.objects.create(
                    work_order=self.work_order,
                    from_status=WorkOrder.Status.PENDING,
                    to_status=WorkOrder.Status.IN_PROGRESS,
                    occurred_at=timezone.now(),
                )

        event = WorkOrderStateEvent.objects.create(
            work_order=self.work_order,
            from_status="",
            to_status=WorkOrder.Status.PENDING,
            occurred_at=timezone.now(),
        )
        self.assertIsNone(event.actor)

    def test_state_event_protects_actor_from_deletion(self):
        WorkOrderStateEvent.objects.create(
            work_order=self.work_order,
            from_status=WorkOrder.Status.PENDING,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.user,
            occurred_at=timezone.now(),
        )

        with self.assertRaises(ProtectedError):
            self.user.delete()
