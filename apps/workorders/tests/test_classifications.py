import uuid
from datetime import UTC, datetime
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.utils import timezone

from apps.assets.models import Asset
from apps.workorders.models import RepairDetails, WorkOrder, WorkOrderClassification
from apps.workorders.services.repairs import update_repair_details
from apps.workorders.services.transitions import create_work_order, transition_work_order

try:
    from apps.workorders.services.classifications import (
        InvalidWorkOrderClassification,
        update_work_order_classification,
    )
except ImportError:
    InvalidWorkOrderClassification = None
    update_work_order_classification = None


def asset_values(**overrides):
    values = {
        "asset_code": "Classification-Pump",
        "name": "Classification pump",
        "model": "CP-200",
        "location": "Room 3",
        "commissioning_year": 2024,
        "owner_name": "Li Wei",
    }
    values.update(overrides)
    return values


class WorkOrderClassificationUpdateTests(TestCase):
    def setUp(self):
        self.assertIsNotNone(
            update_work_order_classification,
            "update_work_order_classification service is not implemented",
        )
        self.assertIsNotNone(
            InvalidWorkOrderClassification,
            "InvalidWorkOrderClassification is not implemented",
        )
        self.asset = Asset.objects.create(**asset_values())
        self.reporter = get_user_model().objects.create_user(
            username="classification-reporter"
        )
        self.classifier = get_user_model().objects.create_user(
            username="classification-maintainer"
        )
        self.reported_at = datetime(2026, 12, 2, 8, 0, tzinfo=UTC)
        self.classified_at = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)
        self.work_order = self.create_order(in_progress=True)
        self.classification = self.work_order.classification

    def create_order(
        self,
        *,
        order_type=WorkOrder.OrderType.REPAIR,
        asset=None,
        in_progress=False,
        order_id=None,
    ):
        work_order = create_work_order(
            asset=asset or self.asset,
            order_type=order_type,
            actor=self.reporter,
        )
        if order_id is not None:
            original_id = work_order.pk
            WorkOrderStateEvent = work_order.state_events.model
            WorkOrderClassification.objects.filter(work_order=work_order).delete()
            RepairDetails.objects.filter(work_order=work_order).delete()
            WorkOrderStateEvent.objects.filter(work_order=work_order).delete()
            WorkOrder.objects.filter(pk=original_id).delete()
            work_order = WorkOrder.objects.create(
                id=order_id,
                asset=asset or self.asset,
                order_type=order_type,
            )
            if order_type == WorkOrder.OrderType.REPAIR:
                RepairDetails.objects.create(work_order=work_order)
            WorkOrderClassification.objects.create(work_order=work_order)
        if in_progress:
            work_order = transition_work_order(
                work_order_id=work_order.pk,
                to_status=WorkOrder.Status.IN_PROGRESS,
                actor=self.classifier,
                expected_state_version=work_order.state_version,
            )
        return work_order

    def valid_values(self, **overrides):
        values = {
            "report_source": WorkOrderClassification.ReportSource.MANUAL_REPORT,
            "reported_by": self.reporter,
            "reported_at": self.reported_at,
            "observed_symptoms": "abnormal vibration",
            "event_classification": (
                WorkOrderClassification.EventClassification.VALID_FAILURE
            ),
            "exclusion_reason": "",
            "exclusion_note": "",
            "duplicate_primary_id": None,
            "actor": self.classifier,
            "classified_at": self.classified_at,
        }
        values.update(overrides)
        return values

    def update(self, *, work_order=None, classification=None, **overrides):
        work_order = work_order or self.work_order
        classification = classification or work_order.classification
        return update_work_order_classification(
            work_order_id=work_order.pk,
            expected_state_version=work_order.state_version,
            expected_classification_version=classification.classification_version,
            **self.valid_values(**overrides),
        )

    def snapshot(self, work_order=None, classification=None):
        work_order = work_order or self.work_order
        classification = classification or work_order.classification
        work_order.refresh_from_db()
        classification.refresh_from_db()
        details_version = None
        if work_order.order_type == WorkOrder.OrderType.REPAIR:
            details = RepairDetails.objects.filter(work_order=work_order).first()
            details_version = None if details is None else details.details_version
        return (
            work_order.status,
            work_order.state_version,
            details_version,
            classification.classification_version,
            classification.report_source,
            classification.reported_by_id,
            classification.reported_at,
            classification.observed_symptoms,
            classification.event_classification,
            classification.exclusion_reason,
            classification.exclusion_note,
            classification.duplicate_primary_id,
            classification.classified_by_id,
            classification.classified_at,
            classification.updated_at,
        )

    def assert_rejected_without_writes(
        self,
        *,
        work_order=None,
        classification=None,
        expected_exception=None,
        expected_state_version=None,
        expected_classification_version=None,
        **overrides,
    ):
        work_order = work_order or self.work_order
        classification = classification or work_order.classification
        original = self.snapshot(work_order, classification)
        values = self.valid_values(**overrides)

        with self.assertRaises(
            expected_exception or InvalidWorkOrderClassification
        ):
            update_work_order_classification(
                work_order_id=work_order.pk,
                expected_state_version=(
                    work_order.state_version
                    if expected_state_version is None
                    else expected_state_version
                ),
                expected_classification_version=(
                    classification.classification_version
                    if expected_classification_version is None
                    else expected_classification_version
                ),
                **values,
            )

        self.assertEqual(self.snapshot(work_order, classification), original)

    def classify_included(self, work_order, **overrides):
        return self.update(
            work_order=work_order,
            classification=work_order.classification,
            **overrides,
        )

    def classify_excluded(self, work_order, *, reason, **overrides):
        values = {
            "event_classification": (
                WorkOrderClassification.EventClassification.EXCLUDED
            ),
            "exclusion_reason": reason,
        }
        values.update(overrides)
        return self.update(
            work_order=work_order,
            classification=work_order.classification,
            **values,
        )

    def test_update_records_manual_valid_failure_and_increments_only_classification_version(
        self,
    ):
        state_version = self.work_order.state_version
        details_version = self.work_order.repair_details.details_version

        result = self.update()

        result.refresh_from_db()
        self.work_order.refresh_from_db()
        self.assertEqual(result.report_source, "manual_report")
        self.assertEqual(result.reported_by, self.reporter)
        self.assertEqual(result.reported_at, self.reported_at)
        self.assertEqual(result.observed_symptoms, "abnormal vibration")
        self.assertEqual(result.event_classification, "valid_failure")
        self.assertEqual(result.exclusion_reason, "")
        self.assertEqual(result.exclusion_note, "")
        self.assertIsNone(result.duplicate_primary)
        self.assertEqual(result.classified_by, self.classifier)
        self.assertEqual(result.classified_at, self.classified_at)
        self.assertEqual(result.classification_version, 1)
        self.assertEqual(self.work_order.state_version, state_version)
        self.assertEqual(
            self.work_order.repair_details.details_version,
            details_version,
        )

    def test_update_records_inspection_rectification_for_repair_and_rectification(self):
        rectification = self.create_order(
            order_type=WorkOrder.OrderType.RECTIFICATION,
            in_progress=True,
        )

        for work_order in (self.work_order, rectification):
            with self.subTest(order_type=work_order.order_type):
                result = self.classify_included(
                    work_order,
                    report_source="inspection_finding",
                    event_classification="inspection_rectification",
                )
                self.assertEqual(result.report_source, "inspection_finding")
                self.assertEqual(
                    result.event_classification,
                    "inspection_rectification",
                )

    def test_update_records_each_structured_exclusion_reason(self):
        primary = self.create_order(in_progress=True)
        self.classify_included(primary)
        reasons = (
            "duplicate",
            "no_fault_reproduced",
            "data_entry_error",
            "reporter_withdrew",
            "request_canceled",
            "other",
        )

        for index, reason in enumerate(reasons, start=10):
            with self.subTest(reason=reason):
                order = self.create_order(
                    in_progress=True,
                    order_id=uuid.UUID(int=index),
                )
                overrides = {}
                if reason == "duplicate":
                    overrides["duplicate_primary_id"] = primary.pk
                if reason == "other":
                    overrides["exclusion_note"] = "vendor request"
                result = self.classify_excluded(
                    order,
                    reason=reason,
                    **overrides,
                )
                self.assertEqual(result.event_classification, "excluded")
                self.assertEqual(result.exclusion_reason, reason)

    def test_update_trims_symptoms_and_other_note(self):
        result = self.update(
            observed_symptoms="  abnormal vibration  ",
            event_classification="excluded",
            exclusion_reason="other",
            exclusion_note="  vendor request  ",
        )

        self.assertEqual(result.observed_symptoms, "abnormal vibration")
        self.assertEqual(result.exclusion_note, "vendor request")

    def test_update_can_store_incomplete_unclassified_report_facts(self):
        result = self.update(
            report_source="manual_report",
            reported_by=self.reporter,
            reported_at=None,
            observed_symptoms="intermittent noise",
            event_classification="",
            actor=None,
            classified_at=None,
        )

        self.assertIsNone(result.reported_at)
        self.assertEqual(result.observed_symptoms, "intermittent noise")
        self.assertEqual(result.event_classification, "")
        self.assertIsNone(result.classified_by)
        self.assertIsNone(result.classified_at)

    def test_update_uses_actor_and_explicit_or_current_classified_time(self):
        explicit = self.update()
        self.assertEqual(explicit.classified_at, self.classified_at)

        before = timezone.now()
        result = self.update(
            classification=explicit,
            classified_at=None,
            event_classification="inspection_rectification",
        )
        after = timezone.now()
        self.assertEqual(result.classified_by, self.classifier)
        self.assertGreaterEqual(result.classified_at, before)
        self.assertLessEqual(result.classified_at, after)

    def test_update_rejects_unknown_enums_without_writes(self):
        for field_name in (
            "report_source",
            "event_classification",
            "exclusion_reason",
        ):
            with self.subTest(field_name=field_name):
                self.assert_rejected_without_writes(**{field_name: "invalid"})

    def test_update_rejects_whitespace_only_symptoms_or_other_note_without_writes(self):
        self.assert_rejected_without_writes(observed_symptoms=" \t ")
        self.assert_rejected_without_writes(
            event_classification="excluded",
            exclusion_reason="other",
            exclusion_note=" \t ",
        )

    def test_update_rejects_naive_reported_or_classified_times_without_writes(self):
        self.assert_rejected_without_writes(
            reported_at=datetime(2026, 12, 2, 8, 0)
        )
        self.assert_rejected_without_writes(
            classified_at=datetime(2026, 12, 2, 9, 0)
        )

    def test_update_rejects_classifier_field_mismatches_without_writes(self):
        self.assert_rejected_without_writes(actor=None)
        self.assert_rejected_without_writes(
            event_classification="",
            exclusion_reason="data_entry_error",
            actor=None,
            classified_at=None,
        )
        self.assert_rejected_without_writes(
            event_classification="valid_failure",
            exclusion_reason="data_entry_error",
        )

    def test_update_rejects_maintenance_awaiting_terminal_and_missing_rows(self):
        maintenance = create_work_order(
            asset=self.asset,
            order_type=WorkOrder.OrderType.MAINTENANCE,
            actor=self.reporter,
        )
        with self.assertRaises(InvalidWorkOrderClassification):
            update_work_order_classification(
                work_order_id=maintenance.pk,
                expected_state_version=maintenance.state_version,
                expected_classification_version=0,
                **self.valid_values(),
            )

        for status in (
            WorkOrder.Status.AWAITING_ACCEPTANCE,
            WorkOrder.Status.CLOSED,
            WorkOrder.Status.WITHDRAWN,
        ):
            with self.subTest(status=status):
                order = self.create_order()
                updates = {"status": status}
                if status in (
                    WorkOrder.Status.AWAITING_ACCEPTANCE,
                    WorkOrder.Status.CLOSED,
                ):
                    updates["execution_completed_at"] = self.classified_at
                if status == WorkOrder.Status.CLOSED:
                    updates["accepted_by"] = self.classifier
                    updates["accepted_at"] = self.classified_at
                WorkOrder.objects.filter(pk=order.pk).update(**updates)
                order.refresh_from_db()
                self.assert_rejected_without_writes(
                    work_order=order,
                    classification=order.classification,
                )

        with self.assertRaises(WorkOrder.DoesNotExist):
            update_work_order_classification(
                work_order_id=uuid.uuid4(),
                expected_state_version=0,
                expected_classification_version=0,
                **self.valid_values(),
            )

        missing = WorkOrder.objects.create(
            asset=self.asset,
            order_type=WorkOrder.OrderType.REPAIR,
            status=WorkOrder.Status.IN_PROGRESS,
        )
        RepairDetails.objects.create(work_order=missing)
        with self.assertRaises(WorkOrderClassification.DoesNotExist):
            update_work_order_classification(
                work_order_id=missing.pk,
                expected_state_version=missing.state_version,
                expected_classification_version=0,
                **self.valid_values(),
            )

    def test_update_rejects_stale_state_and_classification_versions_separately(self):
        self.assert_rejected_without_writes(
            expected_state_version=self.work_order.state_version - 1,
        )
        self.assert_rejected_without_writes(
            expected_classification_version=(
                self.classification.classification_version + 1
            ),
        )

    def test_update_rejects_valid_failure_on_rectification(self):
        rectification = self.create_order(
            order_type=WorkOrder.OrderType.RECTIFICATION,
            in_progress=True,
        )
        self.assert_rejected_without_writes(
            work_order=rectification,
            classification=rectification.classification,
        )

    def test_update_rejects_inspection_rectification_for_stopped_repair(self):
        details = self.work_order.repair_details
        update_repair_details(
            work_order_id=self.work_order.pk,
            expected_state_version=self.work_order.state_version,
            expected_details_version=details.details_version,
            discovered_at=datetime(2026, 12, 2, 9, 0, tzinfo=UTC),
            occurrence_status=RepairDetails.OccurrenceStatus.KNOWN,
            occurred_at=datetime(2026, 12, 2, 8, 0, tzinfo=UTC),
            production_impact=RepairDetails.ProductionImpact.STOPPED,
            stopped_at=datetime(2026, 12, 2, 8, 30, tzinfo=UTC),
            recovered_at=datetime(2026, 12, 2, 10, 0, tzinfo=UTC),
            repair_actions="replaced bearing",
            treatment_result="pump runs normally",
            cause_status=RepairDetails.CauseStatus.IDENTIFIED,
            failure_cause="bearing wear",
            equipment_status=RepairDetails.EquipmentStatus.RESTORED,
        )

        self.assert_rejected_without_writes(
            event_classification="inspection_rectification"
        )

    def test_save_failure_rolls_back_all_fields_and_version(self):
        original = self.snapshot()

        with patch(
            "apps.workorders.services.classifications.WorkOrderClassification.save",
            side_effect=IntegrityError("forced classification save failure"),
        ):
            with self.assertRaises(IntegrityError):
                self.update()

        self.assertEqual(self.snapshot(), original)

    def test_duplicate_requires_same_asset_complete_nonexcluded_primary(self):
        primary = self.create_order(in_progress=True)
        self.classify_included(primary)
        duplicate = self.create_order(
            in_progress=True,
            order_id=uuid.UUID(int=1),
        )

        result = self.classify_excluded(
            duplicate,
            reason="duplicate",
            duplicate_primary_id=primary.pk,
        )

        self.assertEqual(result.duplicate_primary_id, primary.pk)
        self.assertEqual(result.exclusion_reason, "duplicate")

    def test_duplicate_rejects_self_cross_asset_missing_unclassified_and_excluded_primary(
        self,
    ):
        other_asset = Asset.objects.create(
            **asset_values(asset_code="Other-Classification-Pump")
        )
        cross_asset = self.create_order(asset=other_asset, in_progress=True)
        self.classify_included(cross_asset)
        unclassified = self.create_order(in_progress=True)
        excluded = self.create_order(in_progress=True)
        self.classify_excluded(excluded, reason="data_entry_error")

        invalid_primary_ids = (
            self.work_order.pk,
            cross_asset.pk,
            uuid.uuid4(),
            unclassified.pk,
            excluded.pk,
        )
        for primary_id in invalid_primary_ids:
            with self.subTest(primary_id=primary_id):
                self.assert_rejected_without_writes(
                    event_classification="excluded",
                    exclusion_reason="duplicate",
                    duplicate_primary_id=primary_id,
                )

    def test_duplicate_rejects_each_independently_missing_primary_report_fact(self):
        cases = (
            {"report_source": ""},
            {"reported_by": None},
            {"reported_at": None},
            {"observed_symptoms": ""},
        )
        for missing_fact in cases:
            with self.subTest(missing_fact=missing_fact):
                primary = self.create_order(in_progress=True)
                primary_classification = self.classify_included(primary)
                WorkOrderClassification.objects.filter(
                    pk=primary_classification.pk
                ).update(**missing_fact)
                duplicate = self.create_order(in_progress=True)

                self.assert_rejected_without_writes(
                    work_order=duplicate,
                    classification=duplicate.classification,
                    event_classification="excluded",
                    exclusion_reason="duplicate",
                    duplicate_primary_id=primary.pk,
                )

    def test_duplicate_rejects_another_duplicate_as_primary(self):
        primary = self.create_order(in_progress=True)
        self.classify_included(primary)
        first_duplicate = self.create_order(in_progress=True)
        self.classify_excluded(
            first_duplicate,
            reason="duplicate",
            duplicate_primary_id=primary.pk,
        )

        self.assert_rejected_without_writes(
            event_classification="excluded",
            exclusion_reason="duplicate",
            duplicate_primary_id=first_duplicate.pk,
        )

    def test_referenced_primary_cannot_clear_report_facts_or_classification(self):
        primary = self.create_order(in_progress=True)
        primary_classification = self.classify_included(primary)
        duplicate = self.create_order(in_progress=True)
        self.classify_excluded(
            duplicate,
            reason="duplicate",
            duplicate_primary_id=primary.pk,
        )

        for missing_fact in (
            {"report_source": ""},
            {"reported_by": None},
            {"reported_at": None},
            {"observed_symptoms": ""},
        ):
            with self.subTest(missing_fact=missing_fact):
                self.assert_rejected_without_writes(
                    work_order=primary,
                    classification=primary_classification,
                    **missing_fact,
                )
        self.assert_rejected_without_writes(
            work_order=primary,
            classification=primary_classification,
            event_classification="",
            actor=None,
            classified_at=None,
        )

    def test_referenced_primary_cannot_become_excluded_but_can_switch_included_type(
        self,
    ):
        primary = self.create_order(in_progress=True)
        primary_classification = self.classify_included(primary)
        duplicate = self.create_order(in_progress=True)
        self.classify_excluded(
            duplicate,
            reason="duplicate",
            duplicate_primary_id=primary.pk,
        )

        switched = self.update(
            work_order=primary,
            classification=primary_classification,
            event_classification="inspection_rectification",
        )
        self.assertEqual(switched.event_classification, "inspection_rectification")

        self.assert_rejected_without_writes(
            work_order=primary,
            classification=switched,
            event_classification="excluded",
            exclusion_reason="data_entry_error",
        )

    def test_duplicate_primary_is_protected_from_deletion(self):
        primary = self.create_order(in_progress=True)
        self.classify_included(primary)
        duplicate = self.create_order(in_progress=True)
        self.classify_excluded(
            duplicate,
            reason="duplicate",
            duplicate_primary_id=primary.pk,
        )

        with self.assertRaises(ProtectedError):
            primary.delete()
