from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError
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

from apps.workorders.services.transitions import (
    InvalidWorkOrderTransition,
    create_work_order,
)
from apps.workorders.services.repairs import (
    InvalidRepairDetails,
    update_repair_details,
)
from apps.workorders.services.classifications import (
    InvalidWorkOrderClassification,
    update_work_order_classification,
)

try:
    from apps.workorders.services.transitions import transition_work_order
except ImportError:
    transition_work_order = None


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


class WorkOrderCreationTests(TestCase):
    def setUp(self):
        self.assertIsNotNone(
            create_work_order,
            "create_work_order service is not implemented",
        )
        self.asset = Asset.objects.create(**asset_values())
        self.user = get_user_model().objects.create_user(username="operator")

    def test_create_work_order_supports_each_order_type_and_records_creation_event(self):
        for index, order_type in enumerate(
            ("maintenance", "repair", "rectification"),
            start=1,
        ):
            with self.subTest(order_type=order_type):
                asset = Asset.objects.create(
                    **asset_values(asset_code=f"Pump-{index}")
                )
                work_order = create_work_order(
                    asset=asset,
                    order_type=order_type,
                    actor=self.user,
                )

                self.assertEqual(work_order.order_type, order_type)
                self.assertEqual(work_order.status, "pending")
                events = list(work_order.state_events.all())
                self.assertEqual(len(events), 1)
                event = events[0]
                self.assertEqual(event.from_status, "")
                self.assertEqual(event.to_status, "pending")
                self.assertEqual(event.actor, self.user)
                self.assertEqual(event.reason, "")
                self.assertIsNone(event.execution_completed_at)
                self.assertIsNotNone(event.occurred_at)

    def test_create_work_order_accepts_system_actor(self):
        work_order = create_work_order(
            asset=self.asset,
            order_type="maintenance",
        )

        event = work_order.state_events.get()
        self.assertIsNone(event.actor)
        self.assertEqual(event.from_status, "")
        self.assertEqual(event.to_status, "pending")

    def test_create_work_order_uses_supplied_event_time(self):
        occurred_at = datetime(2026, 12, 1, 8, 30, tzinfo=UTC)

        work_order = create_work_order(
            asset=self.asset,
            order_type="repair",
            actor=self.user,
            occurred_at=occurred_at,
        )

        self.assertEqual(work_order.state_events.get().occurred_at, occurred_at)

    def test_create_rejects_an_event_without_a_time_zone_before_writing(self):
        with self.assertRaises(InvalidWorkOrderTransition):
            create_work_order(
                asset=self.asset, order_type="maintenance", occurred_at=datetime(2026, 12, 1, 9)
            )
        self.assertFalse(WorkOrder.objects.exists())
        self.assertFalse(WorkOrderStateEvent.objects.exists())

    def test_create_work_order_rejects_unknown_order_type_without_writes(self):
        with self.assertRaises(InvalidWorkOrderTransition):
            create_work_order(
                asset=self.asset,
                order_type="unknown",
                actor=self.user,
            )

        self.assertEqual(WorkOrder.objects.count(), 0)
        self.assertEqual(WorkOrderStateEvent.objects.count(), 0)

    def test_create_repair_order_creates_blank_details_atomically(self):
        self.assertIsNotNone(RepairDetails, "RepairDetails model is not implemented")

        work_order = create_work_order(
            asset=self.asset,
            order_type=WorkOrder.OrderType.REPAIR,
            actor=self.user,
        )

        details = RepairDetails.objects.get(work_order=work_order)
        self.assertEqual(details.details_version, 0)
        self.assertEqual(details.occurrence_status, "")
        self.assertEqual(details.production_impact, "")
        self.assertEqual(details.cause_status, "")
        self.assertEqual(details.equipment_status, "")
        self.assertEqual(work_order.state_events.count(), 1)

    def test_create_non_repair_orders_do_not_create_details(self):
        self.assertIsNotNone(RepairDetails, "RepairDetails model is not implemented")

        for index, order_type in enumerate(
            (WorkOrder.OrderType.MAINTENANCE, WorkOrder.OrderType.RECTIFICATION),
            start=20,
        ):
            with self.subTest(order_type=order_type):
                work_order = create_work_order(
                    asset=Asset.objects.create(
                        **asset_values(asset_code=f"Pump-{index}")
                    ),
                    order_type=order_type,
                    actor=self.user,
                )
                self.assertFalse(
                    RepairDetails.objects.filter(work_order=work_order).exists()
                )

    def test_repair_creation_rolls_back_details_when_event_write_fails(self):
        self.assertIsNotNone(RepairDetails, "RepairDetails model is not implemented")

        with patch(
            "apps.workorders.services.transitions.WorkOrderStateEvent.objects.create",
            side_effect=IntegrityError("forced event failure"),
        ):
            with self.assertRaises(IntegrityError):
                create_work_order(
                    asset=self.asset,
                    order_type=WorkOrder.OrderType.REPAIR,
                    actor=self.user,
                )

        self.assertEqual(WorkOrder.objects.count(), 0)
        self.assertEqual(RepairDetails.objects.count(), 0)
        if WorkOrderClassification is not None:
            self.assertEqual(WorkOrderClassification.objects.count(), 0)
        self.assertEqual(WorkOrderStateEvent.objects.count(), 0)

    def test_create_reactive_orders_creates_blank_classification(self):
        self.assertIsNotNone(
            WorkOrderClassification,
            "WorkOrderClassification model is not implemented",
        )

        for index, order_type in enumerate(
            (WorkOrder.OrderType.REPAIR, WorkOrder.OrderType.RECTIFICATION),
            start=30,
        ):
            with self.subTest(order_type=order_type):
                work_order = create_work_order(
                    asset=Asset.objects.create(
                        **asset_values(asset_code=f"Pump-{index}")
                    ),
                    order_type=order_type,
                    actor=self.user,
                )

                classification = WorkOrderClassification.objects.get(
                    work_order=work_order
                )
                self.assertEqual(classification.classification_version, 0)
                self.assertEqual(classification.report_source, "")
                self.assertEqual(classification.event_classification, "")

    def test_create_maintenance_order_does_not_create_classification(self):
        self.assertIsNotNone(
            WorkOrderClassification,
            "WorkOrderClassification model is not implemented",
        )

        work_order = create_work_order(
            asset=self.asset,
            order_type=WorkOrder.OrderType.MAINTENANCE,
            actor=self.user,
        )

        self.assertFalse(
            WorkOrderClassification.objects.filter(work_order=work_order).exists()
        )

    def test_reactive_creation_rolls_back_classification_when_event_write_fails(self):
        self.assertIsNotNone(
            WorkOrderClassification,
            "WorkOrderClassification model is not implemented",
        )

        for order_type in (
            WorkOrder.OrderType.REPAIR,
            WorkOrder.OrderType.RECTIFICATION,
        ):
            with self.subTest(order_type=order_type):
                with patch(
                    "apps.workorders.services.transitions.WorkOrderStateEvent.objects.create",
                    side_effect=IntegrityError("forced event failure"),
                ):
                    with self.assertRaises(IntegrityError):
                        create_work_order(
                            asset=self.asset,
                            order_type=order_type,
                            actor=self.user,
                        )

                self.assertEqual(WorkOrder.objects.count(), 0)
                self.assertEqual(RepairDetails.objects.count(), 0)
                self.assertEqual(WorkOrderClassification.objects.count(), 0)
                self.assertEqual(WorkOrderStateEvent.objects.count(), 0)


class WorkOrderTransitionTestBase(TestCase):
    def setUp(self):
        self.assertIsNotNone(
            transition_work_order,
            "transition_work_order service is not implemented",
        )
        self.asset = Asset.objects.create(**asset_values())
        self.maintainer = get_user_model().objects.create_user(username="maintainer")
        self.foreman = get_user_model().objects.create_user(username="foreman")

    def create_pending_order(self):
        return create_work_order(
            asset=self.asset,
            order_type=WorkOrder.OrderType.MAINTENANCE,
            actor=self.maintainer,
        )

    def create_order_in_state(self, status):
        values = {
            "asset": self.asset,
            "order_type": WorkOrder.OrderType.MAINTENANCE,
            "status": status,
        }
        if status in (WorkOrder.Status.AWAITING_ACCEPTANCE, WorkOrder.Status.CLOSED):
            values["execution_completed_at"] = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
        if status == WorkOrder.Status.CLOSED:
            values["accepted_by"] = self.foreman
            values["accepted_at"] = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
        return WorkOrder.objects.create(**values)

    def start_order(self, work_order):
        return transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
        )

    def submit_order(self, work_order, *, completed_at, occurred_at=None):
        return transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
            execution_completed_at=completed_at,
            occurred_at=occurred_at,
        )


class WorkOrderTransitionBehaviorTests(WorkOrderTransitionTestBase):
    def test_completion_and_submission_can_be_the_same_instant_in_different_zones(self):
        from zoneinfo import ZoneInfo

        order = self.create_order_in_state(WorkOrder.Status.IN_PROGRESS)
        submitted = datetime(2026, 12, 1, 9, tzinfo=UTC)
        result = transition_work_order(
            work_order_id=order.pk,
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            actor=self.maintainer,
            expected_state_version=order.state_version,
            execution_completed_at=submitted.astimezone(ZoneInfo("Asia/Shanghai")),
            occurred_at=submitted,
        )
        result.refresh_from_db()
        self.assertEqual(result.execution_completed_at, submitted)

    def test_pending_can_start_and_records_actor_and_event_time(self):
        work_order = self.create_pending_order()
        occurred_at = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)

        result = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
            occurred_at=occurred_at,
        )

        result.refresh_from_db()
        event = result.state_events.get(to_status=WorkOrder.Status.IN_PROGRESS)
        self.assertEqual(result.status, "in_progress")
        self.assertEqual(event.from_status, "pending")
        self.assertEqual(event.to_status, "in_progress")
        self.assertEqual(event.actor, self.maintainer)
        self.assertEqual(event.occurred_at, occurred_at)
        self.assertEqual(event.reason, "")
        self.assertIsNone(event.execution_completed_at)

    def test_pending_and_in_progress_can_withdraw_with_trimmed_reason(self):
        for start_first in (False, True):
            with self.subTest(start_first=start_first):
                work_order = self.create_pending_order()
                expected_from = WorkOrder.Status.PENDING
                if start_first:
                    work_order = self.start_order(work_order)
                    expected_from = WorkOrder.Status.IN_PROGRESS

                event_count = work_order.state_events.count()
                result = transition_work_order(
                    work_order_id=work_order.pk,
                    to_status=WorkOrder.Status.WITHDRAWN,
                    actor=self.maintainer,
                    expected_state_version=work_order.state_version,
                    reason="  request cancelled  ",
                )

                result.refresh_from_db()
                event = result.state_events.order_by("occurred_at", "id").last()
                self.assertEqual(result.status, "withdrawn")
                self.assertEqual(result.state_events.count(), event_count + 1)
                self.assertEqual(event.from_status, expected_from)
                self.assertEqual(event.to_status, "withdrawn")
                self.assertEqual(event.actor, self.maintainer)
                self.assertEqual(event.reason, "request cancelled")
                self.assertIsNone(event.execution_completed_at)

    def test_in_progress_can_submit_with_execution_completion_snapshot(self):
        work_order = self.start_order(self.create_pending_order())
        completed_at = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)

        result = self.submit_order(work_order, completed_at=completed_at)

        result.refresh_from_db()
        event = result.state_events.get(
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE
        )
        self.assertEqual(result.status, "awaiting_acceptance")
        self.assertEqual(result.execution_completed_at, completed_at)
        self.assertEqual(event.from_status, "in_progress")
        self.assertEqual(event.to_status, "awaiting_acceptance")
        self.assertEqual(event.actor, self.maintainer)
        self.assertEqual(event.execution_completed_at, completed_at)

    def test_awaiting_acceptance_can_return_and_preserves_execution_completion(self):
        completed_at = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
        work_order = self.submit_order(
            self.start_order(self.create_pending_order()),
            completed_at=completed_at,
        )

        result = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.foreman,
            expected_state_version=work_order.state_version,
            reason="  incomplete record  ",
        )

        result.refresh_from_db()
        event = result.state_events.get(
            from_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            to_status=WorkOrder.Status.IN_PROGRESS,
        )
        self.assertEqual(result.status, "in_progress")
        self.assertEqual(result.execution_completed_at, completed_at)
        self.assertEqual(event.from_status, "awaiting_acceptance")
        self.assertEqual(event.to_status, "in_progress")
        self.assertEqual(event.actor, self.foreman)
        self.assertEqual(event.reason, "incomplete record")
        self.assertEqual(event.execution_completed_at, completed_at)

    def test_resubmission_replaces_execution_completion_and_preserves_event_history(self):
        first_completion = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
        second_completion = datetime(2026, 12, 1, 11, 0, tzinfo=UTC)
        work_order = self.submit_order(
            self.start_order(self.create_pending_order()),
            completed_at=first_completion,
        )
        work_order = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.foreman,
            expected_state_version=work_order.state_version,
            reason="rework required",
        )

        result = self.submit_order(work_order, completed_at=second_completion)

        result.refresh_from_db()
        submission_events = list(
            result.state_events.filter(
                to_status=WorkOrder.Status.AWAITING_ACCEPTANCE
            ).order_by("occurred_at", "id")
        )
        self.assertEqual(result.execution_completed_at, second_completion)
        self.assertEqual(len(submission_events), 2)
        self.assertEqual(
            [event.execution_completed_at for event in submission_events],
            [first_completion, second_completion],
        )

    def test_acceptance_can_equal_submission_in_another_time_zone(self):
        from zoneinfo import ZoneInfo

        instant = datetime(2026, 12, 1, 9, tzinfo=UTC)
        order = self.submit_order(
            self.create_order_in_state(WorkOrder.Status.IN_PROGRESS),
            completed_at=instant,
            occurred_at=instant,
        )
        closed = transition_work_order(
            work_order_id=order.pk,
            to_status=WorkOrder.Status.CLOSED,
            actor=self.foreman,
            expected_state_version=order.state_version,
            occurred_at=instant.astimezone(ZoneInfo("Asia/Shanghai")),
        )
        closed.refresh_from_db()
        self.assertEqual(closed.status, WorkOrder.Status.CLOSED)
        self.assertEqual(closed.accepted_at, instant)

    def test_awaiting_acceptance_can_close_with_separate_acceptance_fields(self):
        completed_at = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
        accepted_at = datetime(2026, 12, 1, 10, 30, tzinfo=UTC)
        work_order = self.submit_order(
            self.start_order(self.create_pending_order()),
            completed_at=completed_at,
            occurred_at=completed_at + timedelta(minutes=10),
        )

        result = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.CLOSED,
            actor=self.foreman,
            expected_state_version=work_order.state_version,
            occurred_at=accepted_at,
        )

        result.refresh_from_db()
        event = result.state_events.get(to_status=WorkOrder.Status.CLOSED)
        self.assertEqual(result.status, "closed")
        self.assertEqual(result.execution_completed_at, completed_at)
        self.assertEqual(result.accepted_by, self.foreman)
        self.assertEqual(result.accepted_at, accepted_at)
        self.assertEqual(event.from_status, "awaiting_acceptance")
        self.assertEqual(event.to_status, "closed")
        self.assertEqual(event.actor, self.foreman)
        self.assertEqual(event.occurred_at, accepted_at)
        self.assertEqual(event.execution_completed_at, completed_at)

    def test_event_write_failure_rolls_back_work_order_state_and_timestamps(self):
        work_order = self.start_order(self.create_pending_order())
        event_count = work_order.state_events.count()
        completed_at = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)

        with patch(
            "apps.workorders.services.transitions.WorkOrderStateEvent.objects.create",
            side_effect=IntegrityError("forced event failure"),
        ):
            with self.assertRaises(IntegrityError):
                self.submit_order(work_order, completed_at=completed_at)

        work_order.refresh_from_db()
        self.assertEqual(work_order.status, "in_progress")
        self.assertIsNone(work_order.execution_completed_at)
        self.assertEqual(work_order.state_events.count(), event_count)


class WorkOrderTransitionRejectionTests(WorkOrderTransitionTestBase):
    def assert_rejected_without_writes(self, work_order, **transition_values):
        work_order.refresh_from_db()
        transition_values.setdefault(
            "expected_state_version", work_order.state_version
        )
        original = (
            work_order.status,
            work_order.state_version,
            work_order.execution_completed_at,
            work_order.accepted_by_id,
            work_order.accepted_at,
            work_order.state_events.count(),
        )

        with self.assertRaises(InvalidWorkOrderTransition):
            transition_work_order(work_order_id=work_order.pk, **transition_values)

        work_order.refresh_from_db()
        current = (
            work_order.status,
            work_order.state_version,
            work_order.execution_completed_at,
            work_order.accepted_by_id,
            work_order.accepted_at,
            work_order.state_events.count(),
        )
        self.assertEqual(current, original)

    def test_submission_rejects_incomplete_or_future_completion_without_writes(self):
        submitted = datetime(2026, 12, 1, 9, tzinfo=UTC)
        for completed in (date(2026, 12, 1), datetime(2026, 12, 1, 8), submitted + timedelta(seconds=1)):
            with self.subTest(completed=completed):
                self.assert_rejected_without_writes(
                    self.create_order_in_state(WorkOrder.Status.IN_PROGRESS),
                    to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
                    actor=self.maintainer,
                    execution_completed_at=completed,
                    occurred_at=submitted,
                )

    def test_transition_rejects_invalid_event_times_without_writes(self):
        for value in (date(2026, 12, 1), datetime(2026, 12, 1, 8), ""):
            with self.subTest(value=value):
                self.assert_rejected_without_writes(
                    self.create_pending_order(),
                    to_status=WorkOrder.Status.IN_PROGRESS,
                    actor=self.maintainer,
                    occurred_at=value,
                )

    def test_start_and_closure_reject_an_explicit_naive_completion_without_writes(self):
        for initial, target, actor in (
            (WorkOrder.Status.PENDING, WorkOrder.Status.IN_PROGRESS, self.maintainer),
            (WorkOrder.Status.AWAITING_ACCEPTANCE, WorkOrder.Status.CLOSED, self.foreman),
        ):
            with self.subTest(target=target):
                self.assert_rejected_without_writes(
                    self.create_order_in_state(initial),
                    to_status=target,
                    actor=actor,
                    execution_completed_at=datetime(2026, 12, 1, 8),
                    occurred_at=datetime(2026, 12, 1, 10, tzinfo=UTC),
                )

    def test_acceptance_cannot_precede_submission_even_after_completion(self):
        completed = datetime(2026, 12, 1, 9, tzinfo=UTC)
        order = self.submit_order(
            self.start_order(self.create_pending_order()),
            completed_at=completed,
            occurred_at=completed + timedelta(hours=2),
        )
        self.assert_rejected_without_writes(
            order, to_status=WorkOrder.Status.CLOSED, actor=self.foreman,
            occurred_at=completed + timedelta(hours=1),
        )

    def test_acceptance_cannot_precede_stored_execution_even_if_caller_supplies_an_earlier_time(self):
        order = self.create_order_in_state(WorkOrder.Status.AWAITING_ACCEPTANCE)
        self.assert_rejected_without_writes(
            order, to_status=WorkOrder.Status.CLOSED, actor=self.foreman,
            occurred_at=order.execution_completed_at - timedelta(seconds=1),
            execution_completed_at=order.execution_completed_at - timedelta(hours=1),
        )

    def test_acceptance_checks_all_submissions_even_when_resubmission_is_backdated(self):
        completed = datetime(2026, 12, 1, 9, tzinfo=UTC)
        order = self.submit_order(
            self.create_order_in_state(WorkOrder.Status.IN_PROGRESS),
            completed_at=completed,
            occurred_at=completed + timedelta(hours=3),
        )
        returned = transition_work_order(
            work_order_id=order.pk, to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.foreman, reason="rework", expected_state_version=order.state_version,
            occurred_at=completed + timedelta(hours=4),
        )
        resubmitted = self.submit_order(
            returned, completed_at=completed, occurred_at=completed + timedelta(hours=1)
        )
        self.assert_rejected_without_writes(
            resubmitted, to_status=WorkOrder.Status.CLOSED, actor=self.foreman,
            occurred_at=completed + timedelta(hours=2),
        )

    def test_transition_rejects_unknown_target_without_writes(self):
        self.assert_rejected_without_writes(
            self.create_pending_order(),
            to_status="unknown",
            actor=self.maintainer,
        )

    def test_transition_rejects_missing_actor_without_writes(self):
        self.assert_rejected_without_writes(
            self.create_pending_order(),
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=None,
        )

    def test_transition_rejects_every_disallowed_and_self_edge_without_writes(self):
        legal_edges = {
            (WorkOrder.Status.PENDING, WorkOrder.Status.IN_PROGRESS),
            (WorkOrder.Status.PENDING, WorkOrder.Status.WITHDRAWN),
            (WorkOrder.Status.IN_PROGRESS, WorkOrder.Status.AWAITING_ACCEPTANCE),
            (WorkOrder.Status.IN_PROGRESS, WorkOrder.Status.WITHDRAWN),
            (WorkOrder.Status.AWAITING_ACCEPTANCE, WorkOrder.Status.IN_PROGRESS),
            (WorkOrder.Status.AWAITING_ACCEPTANCE, WorkOrder.Status.CLOSED),
        }

        for from_status in WorkOrder.Status.values:
            for to_status in WorkOrder.Status.values:
                if (from_status, to_status) in legal_edges:
                    continue
                with self.subTest(from_status=from_status, to_status=to_status):
                    self.assert_rejected_without_writes(
                        self.create_order_in_state(from_status),
                        to_status=to_status,
                        actor=self.maintainer,
                    )

    def test_return_and_withdraw_reject_missing_empty_and_whitespace_reason(self):
        reason_required_edges = (
            (WorkOrder.Status.PENDING, WorkOrder.Status.WITHDRAWN),
            (WorkOrder.Status.IN_PROGRESS, WorkOrder.Status.WITHDRAWN),
            (WorkOrder.Status.AWAITING_ACCEPTANCE, WorkOrder.Status.IN_PROGRESS),
        )

        for from_status, to_status in reason_required_edges:
            for reason in (None, "", "   "):
                with self.subTest(
                    from_status=from_status,
                    to_status=to_status,
                    reason=reason,
                ):
                    values = {
                        "to_status": to_status,
                        "actor": self.maintainer,
                    }
                    if reason is not None:
                        values["reason"] = reason
                    self.assert_rejected_without_writes(
                        self.create_order_in_state(from_status),
                        **values,
                    )

    def test_submit_rejects_missing_execution_completion(self):
        self.assert_rejected_without_writes(
            self.create_order_in_state(WorkOrder.Status.IN_PROGRESS),
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            actor=self.maintainer,
        )

    def test_repeated_and_terminal_transitions_do_not_append_events(self):
        work_order = self.start_order(self.create_pending_order())
        self.assert_rejected_without_writes(
            work_order,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.maintainer,
        )

        for terminal_status in (WorkOrder.Status.CLOSED, WorkOrder.Status.WITHDRAWN):
            with self.subTest(terminal_status=terminal_status):
                self.assert_rejected_without_writes(
                    self.create_order_in_state(terminal_status),
                    to_status=WorkOrder.Status.PENDING,
                    actor=self.maintainer,
                )

    def test_stale_revision_cannot_close_a_resubmitted_work_order(self):
        first_completion = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
        second_completion = datetime(2026, 12, 1, 11, 0, tzinfo=UTC)
        work_order = self.submit_order(
            self.start_order(self.create_pending_order()),
            completed_at=first_completion,
        )
        stale_state_version = work_order.state_version

        work_order = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.foreman,
            reason="rework required",
            expected_state_version=work_order.state_version,
        )
        work_order = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            actor=self.maintainer,
            execution_completed_at=second_completion,
            expected_state_version=work_order.state_version,
        )
        event_count = work_order.state_events.count()

        with self.assertRaises(InvalidWorkOrderTransition):
            transition_work_order(
                work_order_id=work_order.pk,
                to_status=WorkOrder.Status.CLOSED,
                actor=self.foreman,
                expected_state_version=stale_state_version,
            )

        work_order.refresh_from_db()
        self.assertEqual(work_order.status, WorkOrder.Status.AWAITING_ACCEPTANCE)
        self.assertEqual(work_order.execution_completed_at, second_completion)
        self.assertIsNone(work_order.accepted_by)
        self.assertIsNone(work_order.accepted_at)
        self.assertEqual(work_order.state_events.count(), event_count)

    def test_accepted_user_is_protected_from_deletion(self):
        completed_at = timezone.now()
        WorkOrder.objects.create(
            asset=self.asset,
            order_type=WorkOrder.OrderType.REPAIR,
            status=WorkOrder.Status.CLOSED,
            execution_completed_at=completed_at,
            accepted_by=self.foreman,
            accepted_at=completed_at,
        )

        with self.assertRaises(ProtectedError):
            self.foreman.delete()


_CURRENT_DETAILS_VERSION = object()
_CURRENT_CLASSIFICATION_VERSION = object()


class RepairWorkOrderTransitionTests(TestCase):
    def setUp(self):
        self.asset = Asset.objects.create(
            **asset_values(asset_code="Repair-Transition-Pump")
        )
        self.maintainer = get_user_model().objects.create_user(
            username="repair-transition-maintainer"
        )
        self.foreman = get_user_model().objects.create_user(
            username="repair-transition-foreman"
        )
        self.completed_at = datetime(2026, 12, 2, 11, 0, tzinfo=UTC)

    def complete_values(self, **overrides):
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

    def classification_values(self, **overrides):
        values = {
            "report_source": WorkOrderClassification.ReportSource.MANUAL_REPORT,
            "reported_by": self.maintainer,
            "reported_at": datetime(2026, 12, 2, 8, 0, tzinfo=UTC),
            "observed_symptoms": "abnormal vibration",
            "event_classification": (
                WorkOrderClassification.EventClassification.VALID_FAILURE
            ),
            "exclusion_reason": "",
            "exclusion_note": "",
            "duplicate_primary_id": None,
            "actor": self.maintainer,
            "classified_at": datetime(2026, 12, 2, 10, 30, tzinfo=UTC),
        }
        values.update(overrides)
        return values

    def create_repair_in_progress(self):
        work_order = create_work_order(
            asset=self.asset,
            order_type=WorkOrder.OrderType.REPAIR,
            actor=self.maintainer,
        )
        return transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
        )

    def populate_details(self, work_order, **overrides):
        details = RepairDetails.objects.get(work_order=work_order)
        return update_repair_details(
            work_order_id=work_order.pk,
            expected_state_version=work_order.state_version,
            expected_details_version=details.details_version,
            **self.complete_values(**overrides),
        )

    def populate_classification(self, work_order, **overrides):
        classification = work_order.classification
        return update_work_order_classification(
            work_order_id=work_order.pk,
            expected_state_version=work_order.state_version,
            expected_classification_version=(
                classification.classification_version
            ),
            **self.classification_values(**overrides),
        )

    def submit_repair(
        self,
        work_order,
        details,
        *,
        expected_details_version=_CURRENT_DETAILS_VERSION,
        expected_classification_version=_CURRENT_CLASSIFICATION_VERSION,
    ):
        if expected_details_version is _CURRENT_DETAILS_VERSION:
            expected_details_version = details.details_version
        classification = work_order.classification
        if classification.event_classification == "":
            classification = self.populate_classification(work_order)
        if expected_classification_version is _CURRENT_CLASSIFICATION_VERSION:
            expected_classification_version = classification.classification_version
        return transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
            expected_repair_details_version=expected_details_version,
            expected_classification_version=expected_classification_version,
            execution_completed_at=self.completed_at,
        )

    def close_repair(
        self,
        work_order,
        details,
        *,
        expected_details_version=_CURRENT_DETAILS_VERSION,
        expected_classification_version=_CURRENT_CLASSIFICATION_VERSION,
    ):
        if expected_details_version is _CURRENT_DETAILS_VERSION:
            expected_details_version = details.details_version
        classification = work_order.classification
        if expected_classification_version is _CURRENT_CLASSIFICATION_VERSION:
            expected_classification_version = classification.classification_version
        return transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.CLOSED,
            actor=self.foreman,
            expected_state_version=work_order.state_version,
            expected_repair_details_version=expected_details_version,
            expected_classification_version=expected_classification_version,
        )

    def details_snapshot(self, details):
        details.refresh_from_db()
        return (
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
        )

    def transition_snapshot(self, work_order, details):
        work_order.refresh_from_db()
        classification = WorkOrderClassification.objects.get(work_order=work_order)
        return (
            work_order.status,
            work_order.state_version,
            work_order.execution_completed_at,
            work_order.accepted_by_id,
            work_order.accepted_at,
            work_order.state_events.count(),
            self.details_snapshot(details),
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
        )

    def assert_complete_submission(self, **detail_overrides):
        work_order = self.create_repair_in_progress()
        details = self.populate_details(work_order, **detail_overrides)
        original_details = self.details_snapshot(details)
        original_state_version = work_order.state_version
        original_event_count = work_order.state_events.count()

        result = self.submit_repair(work_order, details)

        result.refresh_from_db()
        self.assertEqual(result.status, WorkOrder.Status.AWAITING_ACCEPTANCE)
        self.assertEqual(result.state_version, original_state_version + 1)
        self.assertEqual(result.execution_completed_at, self.completed_at)
        self.assertEqual(result.state_events.count(), original_event_count + 1)
        self.assertEqual(self.details_snapshot(details), original_details)

    def test_complete_identified_cause_repair_can_submit(self):
        self.assert_complete_submission()

    def test_complete_pending_cause_repair_can_submit(self):
        self.assert_complete_submission(
            cause_status=RepairDetails.CauseStatus.PENDING_ANALYSIS,
            failure_cause="",
        )

    def test_not_restored_repair_can_submit_for_foreman_review(self):
        self.assert_complete_submission(
            equipment_status=RepairDetails.EquipmentStatus.NOT_RESTORED,
        )

    def test_repair_submission_rejects_each_missing_or_invalid_required_value(self):
        cases = (
            ("missing discovery", {"discovered_at": None}, None),
            (
                "unrecorded occurrence",
                {
                    "occurrence_status": RepairDetails.OccurrenceStatus.UNRECORDED,
                    "occurred_at": None,
                },
                None,
            ),
            (
                "unrecorded production impact",
                {
                    "production_impact": RepairDetails.ProductionImpact.UNRECORDED,
                    "stopped_at": None,
                    "recovered_at": None,
                },
                None,
            ),
            ("blank actions", {"repair_actions": ""}, None),
            ("whitespace actions", {}, {"repair_actions": "   "}),
            ("blank result", {"treatment_result": ""}, None),
            ("whitespace result", {}, {"treatment_result": "   "}),
            (
                "unrecorded cause",
                {
                    "cause_status": RepairDetails.CauseStatus.UNRECORDED,
                    "failure_cause": "",
                },
                None,
            ),
            (
                "whitespace identified cause",
                {},
                {"failure_cause": "   "},
            ),
            (
                "unrecorded equipment status",
                {"equipment_status": RepairDetails.EquipmentStatus.UNRECORDED},
                None,
            ),
        )

        for label, overrides, direct_update in cases:
            with self.subTest(label=label):
                work_order = self.create_repair_in_progress()
                details = self.populate_details(work_order, **overrides)
                if direct_update:
                    RepairDetails.objects.filter(pk=details.pk).update(
                        **direct_update
                    )
                    details.refresh_from_db()
                self.populate_classification(work_order)
                original = self.transition_snapshot(work_order, details)

                with self.assertRaises(InvalidWorkOrderTransition):
                    self.submit_repair(work_order, details)

                self.assertEqual(
                    self.transition_snapshot(work_order, details),
                    original,
                )

        for label, expected_version in (
            ("missing details version", None),
            ("stale details version", 999),
        ):
            with self.subTest(label=label):
                work_order = self.create_repair_in_progress()
                details = self.populate_details(work_order)
                self.populate_classification(work_order)
                original = self.transition_snapshot(work_order, details)

                with self.assertRaises(InvalidWorkOrderTransition):
                    self.submit_repair(
                        work_order,
                        details,
                        expected_details_version=expected_version,
                    )

                self.assertEqual(
                    self.transition_snapshot(work_order, details),
                    original,
                )

    def test_restored_identified_cause_repair_can_close(self):
        work_order = self.create_repair_in_progress()
        details = self.populate_details(work_order)
        work_order = self.submit_repair(work_order, details)

        result = self.close_repair(work_order, details)

        result.refresh_from_db()
        self.assertEqual(result.status, WorkOrder.Status.CLOSED)
        self.assertEqual(result.accepted_by, self.foreman)
        self.assertIsNotNone(result.accepted_at)
        self.assertFalse(RepairDetails.objects.get(pk=details.pk).needs_cause_follow_up)

    def test_restored_pending_cause_repair_can_close_and_needs_follow_up(self):
        work_order = self.create_repair_in_progress()
        details = self.populate_details(
            work_order,
            cause_status=RepairDetails.CauseStatus.PENDING_ANALYSIS,
            failure_cause="",
        )
        work_order = self.submit_repair(work_order, details)

        self.close_repair(work_order, details)

        self.assertTrue(RepairDetails.objects.get(pk=details.pk).needs_cause_follow_up)

    def test_not_restored_repair_cannot_close_without_writes(self):
        work_order = self.create_repair_in_progress()
        details = self.populate_details(
            work_order,
            equipment_status=RepairDetails.EquipmentStatus.NOT_RESTORED,
        )
        work_order = self.submit_repair(work_order, details)
        original = self.transition_snapshot(work_order, details)

        with self.assertRaises(InvalidWorkOrderTransition):
            self.close_repair(work_order, details)

        self.assertEqual(self.transition_snapshot(work_order, details), original)

    def test_close_rejects_missing_or_stale_details_version_without_writes(self):
        work_order = self.create_repair_in_progress()
        details = self.populate_details(work_order)
        work_order = self.submit_repair(work_order, details)

        for label, expected_version in (
            ("missing", None),
            ("stale", details.details_version + 1),
        ):
            with self.subTest(label=label):
                original = self.transition_snapshot(work_order, details)
                with self.assertRaises(InvalidWorkOrderTransition):
                    self.close_repair(
                        work_order,
                        details,
                        expected_details_version=expected_version,
                    )
                self.assertEqual(
                    self.transition_snapshot(work_order, details),
                    original,
                )

    def test_return_edit_resubmit_requires_the_new_details_version(self):
        work_order = self.create_repair_in_progress()
        details = self.populate_details(work_order)
        original_details_version = details.details_version
        work_order = self.submit_repair(work_order, details)
        work_order = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.foreman,
            expected_state_version=work_order.state_version,
            reason="repair record needs revision",
        )
        details = update_repair_details(
            work_order_id=work_order.pk,
            expected_state_version=work_order.state_version,
            expected_details_version=details.details_version,
            **self.complete_values(repair_actions="replaced bearing and seal"),
        )
        original = self.transition_snapshot(work_order, details)

        with self.assertRaises(InvalidWorkOrderTransition):
            self.submit_repair(
                work_order,
                details,
                expected_details_version=original_details_version,
            )

        self.assertEqual(self.transition_snapshot(work_order, details), original)
        result = self.submit_repair(work_order, details)
        self.assertEqual(result.status, WorkOrder.Status.AWAITING_ACCEPTANCE)

    def test_repair_details_cannot_change_while_awaiting_acceptance(self):
        work_order = self.create_repair_in_progress()
        details = self.populate_details(work_order)
        work_order = self.submit_repair(work_order, details)

        with self.assertRaises(InvalidRepairDetails):
            update_repair_details(
                work_order_id=work_order.pk,
                expected_state_version=work_order.state_version,
                expected_details_version=details.details_version,
                **self.complete_values(repair_actions="unexpected edit"),
            )

    def test_non_repair_transitions_do_not_require_repair_details_version(self):
        work_order = create_work_order(
            asset=self.asset,
            order_type=WorkOrder.OrderType.MAINTENANCE,
            actor=self.maintainer,
        )
        work_order = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
        )

        result = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
            execution_completed_at=self.completed_at,
        )

        self.assertEqual(result.status, WorkOrder.Status.AWAITING_ACCEPTANCE)

    def test_event_failure_rolls_back_repair_submission_state_and_event(self):
        work_order = self.create_repair_in_progress()
        details = self.populate_details(work_order)
        self.populate_classification(work_order)
        original = self.transition_snapshot(work_order, details)

        with patch(
            "apps.workorders.services.transitions.WorkOrderStateEvent.objects.create",
            side_effect=IntegrityError("forced event failure"),
        ):
            with self.assertRaises(IntegrityError):
                self.submit_repair(work_order, details)

        self.assertEqual(self.transition_snapshot(work_order, details), original)

    def test_complete_valid_failure_repair_can_submit_with_classification_version(self):
        work_order = self.create_repair_in_progress()
        details = self.populate_details(work_order)
        classification = self.populate_classification(work_order)

        result = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
            expected_repair_details_version=details.details_version,
            expected_classification_version=classification.classification_version,
            execution_completed_at=self.completed_at,
        )

        self.assertEqual(result.status, WorkOrder.Status.AWAITING_ACCEPTANCE)

    def test_complete_not_stopped_repair_can_submit_as_inspection_rectification(self):
        work_order = self.create_repair_in_progress()
        details = self.populate_details(
            work_order,
            production_impact=RepairDetails.ProductionImpact.NOT_STOPPED,
            stopped_at=None,
            recovered_at=None,
        )
        classification = self.populate_classification(
            work_order,
            report_source=WorkOrderClassification.ReportSource.INSPECTION_FINDING,
            event_classification=(
                WorkOrderClassification.EventClassification.INSPECTION_RECTIFICATION
            ),
        )

        result = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
            expected_repair_details_version=details.details_version,
            expected_classification_version=classification.classification_version,
            execution_completed_at=self.completed_at,
        )

        self.assertEqual(result.status, WorkOrder.Status.AWAITING_ACCEPTANCE)

    def test_complete_rectification_can_submit_as_inspection_rectification(self):
        work_order = create_work_order(
            asset=self.asset,
            order_type=WorkOrder.OrderType.RECTIFICATION,
            actor=self.maintainer,
        )
        work_order = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
        )
        classification = self.populate_classification(
            work_order,
            report_source=WorkOrderClassification.ReportSource.INSPECTION_FINDING,
            event_classification=(
                WorkOrderClassification.EventClassification.INSPECTION_RECTIFICATION
            ),
        )

        result = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
            expected_classification_version=classification.classification_version,
            execution_completed_at=self.completed_at,
        )

        self.assertEqual(result.status, WorkOrder.Status.AWAITING_ACCEPTANCE)

    def test_not_stopped_repair_can_submit_as_valid_failure(self):
        work_order = self.create_repair_in_progress()
        details = self.populate_details(
            work_order,
            production_impact=RepairDetails.ProductionImpact.NOT_STOPPED,
            stopped_at=None,
            recovered_at=None,
        )
        classification = self.populate_classification(work_order)

        result = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
            expected_repair_details_version=details.details_version,
            expected_classification_version=classification.classification_version,
            execution_completed_at=self.completed_at,
        )

        self.assertEqual(result.status, WorkOrder.Status.AWAITING_ACCEPTANCE)

    def test_submission_rejects_missing_report_fact_unclassified_or_excluded(self):
        cases = (
            "unclassified",
            "missing_report_time",
            "excluded",
        )
        for case in cases:
            with self.subTest(case=case):
                work_order = self.create_repair_in_progress()
                details = self.populate_details(work_order)
                classification = work_order.classification
                if case == "missing_report_time":
                    classification = self.populate_classification(
                        work_order,
                        reported_at=None,
                    )
                elif case == "excluded":
                    classification = self.populate_classification(
                        work_order,
                        event_classification=(
                            WorkOrderClassification.EventClassification.EXCLUDED
                        ),
                        exclusion_reason=(
                            WorkOrderClassification.ExclusionReason.DATA_ENTRY_ERROR
                        ),
                    )
                original = self.transition_snapshot(work_order, details)

                with self.assertRaises(InvalidWorkOrderTransition):
                    transition_work_order(
                        work_order_id=work_order.pk,
                        to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
                        actor=self.maintainer,
                        expected_state_version=work_order.state_version,
                        expected_repair_details_version=details.details_version,
                        expected_classification_version=(
                            classification.classification_version
                        ),
                        execution_completed_at=self.completed_at,
                    )

                self.assertEqual(
                    self.transition_snapshot(work_order, details),
                    original,
                )

    def test_submission_rejects_missing_or_stale_classification_version_without_writes(
        self,
    ):
        work_order = self.create_repair_in_progress()
        details = self.populate_details(work_order)
        classification = self.populate_classification(work_order)

        for expected_version in (None, classification.classification_version + 1):
            with self.subTest(expected_version=expected_version):
                original = self.transition_snapshot(work_order, details)
                with self.assertRaises(InvalidWorkOrderTransition):
                    transition_work_order(
                        work_order_id=work_order.pk,
                        to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
                        actor=self.maintainer,
                        expected_state_version=work_order.state_version,
                        expected_repair_details_version=details.details_version,
                        expected_classification_version=expected_version,
                        execution_completed_at=self.completed_at,
                    )
                self.assertEqual(
                    self.transition_snapshot(work_order, details),
                    original,
                )

    def test_stopped_repair_cannot_submit_as_inspection_rectification(self):
        work_order = self.create_repair_in_progress()
        details = self.populate_details(work_order)
        classification = self.populate_classification(work_order)
        WorkOrderClassification.objects.filter(pk=classification.pk).update(
            event_classification=(
                WorkOrderClassification.EventClassification.INSPECTION_RECTIFICATION
            )
        )
        classification.refresh_from_db()
        original = self.transition_snapshot(work_order, details)

        with self.assertRaises(InvalidWorkOrderTransition):
            transition_work_order(
                work_order_id=work_order.pk,
                to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
                actor=self.maintainer,
                expected_state_version=work_order.state_version,
                expected_repair_details_version=details.details_version,
                expected_classification_version=classification.classification_version,
                execution_completed_at=self.completed_at,
            )

        self.assertEqual(self.transition_snapshot(work_order, details), original)

    def test_complete_exclusion_can_withdraw_from_pending_or_in_progress(self):
        for start_first in (False, True):
            with self.subTest(start_first=start_first):
                work_order = create_work_order(
                    asset=self.asset,
                    order_type=WorkOrder.OrderType.RECTIFICATION,
                    actor=self.maintainer,
                )
                if start_first:
                    work_order = transition_work_order(
                        work_order_id=work_order.pk,
                        to_status=WorkOrder.Status.IN_PROGRESS,
                        actor=self.maintainer,
                        expected_state_version=work_order.state_version,
                    )
                classification = self.populate_classification(
                    work_order,
                    event_classification=(
                        WorkOrderClassification.EventClassification.EXCLUDED
                    ),
                    exclusion_reason=(
                        WorkOrderClassification.ExclusionReason.REQUEST_CANCELED
                    ),
                )

                result = transition_work_order(
                    work_order_id=work_order.pk,
                    to_status=WorkOrder.Status.WITHDRAWN,
                    actor=self.maintainer,
                    expected_state_version=work_order.state_version,
                    expected_classification_version=(
                        classification.classification_version
                    ),
                    reason="  request canceled by production  ",
                )

                self.assertEqual(result.status, WorkOrder.Status.WITHDRAWN)
                event = result.state_events.order_by("occurred_at", "id").last()
                self.assertEqual(event.reason, "request canceled by production")
                classification.refresh_from_db()
                self.assertEqual(classification.exclusion_reason, "request_canceled")

    def test_withdrawal_rejects_included_or_incomplete_classification(self):
        for case in ("included", "incomplete"):
            with self.subTest(case=case):
                work_order = create_work_order(
                    asset=self.asset,
                    order_type=WorkOrder.OrderType.RECTIFICATION,
                    actor=self.maintainer,
                )
                classification = work_order.classification
                if case == "included":
                    classification = self.populate_classification(
                        work_order,
                        event_classification=(
                            WorkOrderClassification.EventClassification.INSPECTION_RECTIFICATION
                        ),
                    )
                event_count = work_order.state_events.count()

                with self.assertRaises(InvalidWorkOrderTransition):
                    transition_work_order(
                        work_order_id=work_order.pk,
                        to_status=WorkOrder.Status.WITHDRAWN,
                        actor=self.maintainer,
                        expected_state_version=work_order.state_version,
                        expected_classification_version=(
                            classification.classification_version
                        ),
                        reason="withdraw request",
                    )

                work_order.refresh_from_db()
                self.assertEqual(work_order.status, WorkOrder.Status.PENDING)
                self.assertEqual(work_order.state_events.count(), event_count)

    def test_withdrawal_rejects_excluded_classification_with_missing_report_fact(self):
        work_order = self.create_repair_in_progress()
        details = work_order.repair_details
        classification = self.populate_classification(
            work_order,
            event_classification=WorkOrderClassification.EventClassification.EXCLUDED,
            exclusion_reason=WorkOrderClassification.ExclusionReason.DATA_ENTRY_ERROR,
        )
        WorkOrderClassification.objects.filter(pk=classification.pk).update(
            reported_at=None
        )
        classification.refresh_from_db()
        original = self.transition_snapshot(work_order, details)

        with self.assertRaises(InvalidWorkOrderTransition):
            transition_work_order(
                work_order_id=work_order.pk,
                to_status=WorkOrder.Status.WITHDRAWN,
                actor=self.maintainer,
                expected_state_version=work_order.state_version,
                expected_classification_version=(
                    classification.classification_version
                ),
                reason="invalid report",
            )

        self.assertEqual(self.transition_snapshot(work_order, details), original)

    def test_withdrawal_rejects_missing_or_stale_classification_version(self):
        for expected_version in (None, 999):
            with self.subTest(expected_version=expected_version):
                work_order = self.create_repair_in_progress()
                details = work_order.repair_details
                self.populate_classification(
                    work_order,
                    event_classification=(
                        WorkOrderClassification.EventClassification.EXCLUDED
                    ),
                    exclusion_reason=(
                        WorkOrderClassification.ExclusionReason.DATA_ENTRY_ERROR
                    ),
                )
                original = self.transition_snapshot(work_order, details)

                with self.assertRaises(InvalidWorkOrderTransition):
                    transition_work_order(
                        work_order_id=work_order.pk,
                        to_status=WorkOrder.Status.WITHDRAWN,
                        actor=self.maintainer,
                        expected_state_version=work_order.state_version,
                        expected_classification_version=expected_version,
                        reason="invalid version",
                    )

                self.assertEqual(
                    self.transition_snapshot(work_order, details),
                    original,
                )

    def test_withdrawal_requires_both_structured_exclusion_and_state_event_reason(self):
        work_order = create_work_order(
            asset=self.asset,
            order_type=WorkOrder.OrderType.RECTIFICATION,
            actor=self.maintainer,
        )
        classification = self.populate_classification(
            work_order,
            event_classification=WorkOrderClassification.EventClassification.EXCLUDED,
            exclusion_reason=WorkOrderClassification.ExclusionReason.REPORTER_WITHDREW,
        )

        with self.assertRaises(InvalidWorkOrderTransition):
            transition_work_order(
                work_order_id=work_order.pk,
                to_status=WorkOrder.Status.WITHDRAWN,
                actor=self.maintainer,
                expected_state_version=work_order.state_version,
                expected_classification_version=classification.classification_version,
                reason="   ",
            )

        included = create_work_order(
            asset=self.asset,
            order_type=WorkOrder.OrderType.RECTIFICATION,
            actor=self.maintainer,
        )
        included_classification = self.populate_classification(
            included,
            event_classification=(
                WorkOrderClassification.EventClassification.INSPECTION_RECTIFICATION
            ),
        )
        with self.assertRaises(InvalidWorkOrderTransition):
            transition_work_order(
                work_order_id=included.pk,
                to_status=WorkOrder.Status.WITHDRAWN,
                actor=self.maintainer,
                expected_state_version=included.state_version,
                expected_classification_version=(
                    included_classification.classification_version
                ),
                reason="withdraw request",
            )

    def test_duplicate_withdrawal_preserves_primary_link_and_excludes_duplicate_event(self):
        primary = self.create_repair_in_progress()
        primary_classification = self.populate_classification(primary)
        duplicate = create_work_order(
            asset=self.asset,
            order_type=WorkOrder.OrderType.REPAIR,
            actor=self.maintainer,
        )
        duplicate_classification = self.populate_classification(
            duplicate,
            event_classification=WorkOrderClassification.EventClassification.EXCLUDED,
            exclusion_reason=WorkOrderClassification.ExclusionReason.DUPLICATE,
            duplicate_primary_id=primary.pk,
        )

        result = transition_work_order(
            work_order_id=duplicate.pk,
            to_status=WorkOrder.Status.WITHDRAWN,
            actor=self.maintainer,
            expected_state_version=duplicate.state_version,
            expected_classification_version=(
                duplicate_classification.classification_version
            ),
            reason="duplicate report",
        )

        duplicate_classification.refresh_from_db()
        primary_classification.refresh_from_db()
        self.assertEqual(result.status, WorkOrder.Status.WITHDRAWN)
        self.assertEqual(duplicate_classification.duplicate_primary_id, primary.pk)
        self.assertTrue(primary_classification.is_valid_failure)

    def test_maintenance_withdrawal_does_not_require_classification_version(self):
        work_order = create_work_order(
            asset=self.asset,
            order_type=WorkOrder.OrderType.MAINTENANCE,
            actor=self.maintainer,
        )

        result = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.WITHDRAWN,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
            reason="maintenance request canceled",
        )

        self.assertEqual(result.status, WorkOrder.Status.WITHDRAWN)

    def test_valid_failure_and_rectification_close_with_exact_classification_version(self):
        repair = self.create_repair_in_progress()
        repair_details = self.populate_details(repair)
        repair_classification = self.populate_classification(repair)
        repair = transition_work_order(
            work_order_id=repair.pk,
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            actor=self.maintainer,
            expected_state_version=repair.state_version,
            expected_repair_details_version=repair_details.details_version,
            expected_classification_version=(
                repair_classification.classification_version
            ),
            execution_completed_at=self.completed_at,
        )
        repair = transition_work_order(
            work_order_id=repair.pk,
            to_status=WorkOrder.Status.CLOSED,
            actor=self.foreman,
            expected_state_version=repair.state_version,
            expected_repair_details_version=repair_details.details_version,
            expected_classification_version=(
                repair_classification.classification_version
            ),
        )
        self.assertEqual(repair.status, WorkOrder.Status.CLOSED)

        rectification = create_work_order(
            asset=self.asset,
            order_type=WorkOrder.OrderType.RECTIFICATION,
            actor=self.maintainer,
        )
        rectification = transition_work_order(
            work_order_id=rectification.pk,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.maintainer,
            expected_state_version=rectification.state_version,
        )
        rectification_classification = self.populate_classification(
            rectification,
            event_classification=(
                WorkOrderClassification.EventClassification.INSPECTION_RECTIFICATION
            ),
        )
        rectification = transition_work_order(
            work_order_id=rectification.pk,
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            actor=self.maintainer,
            expected_state_version=rectification.state_version,
            expected_classification_version=(
                rectification_classification.classification_version
            ),
            execution_completed_at=self.completed_at,
        )
        rectification = transition_work_order(
            work_order_id=rectification.pk,
            to_status=WorkOrder.Status.CLOSED,
            actor=self.foreman,
            expected_state_version=rectification.state_version,
            expected_classification_version=(
                rectification_classification.classification_version
            ),
        )
        self.assertEqual(rectification.status, WorkOrder.Status.CLOSED)

    def test_close_rejects_missing_stale_incomplete_or_excluded_classification(self):
        variants = ("missing", "stale", "incomplete", "excluded")
        for variant in variants:
            with self.subTest(variant=variant):
                work_order = self.create_repair_in_progress()
                details = self.populate_details(work_order)
                classification = self.populate_classification(work_order)
                work_order = transition_work_order(
                    work_order_id=work_order.pk,
                    to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
                    actor=self.maintainer,
                    expected_state_version=work_order.state_version,
                    expected_repair_details_version=details.details_version,
                    expected_classification_version=(
                        classification.classification_version
                    ),
                    execution_completed_at=self.completed_at,
                )
                expected_version = classification.classification_version
                if variant == "missing":
                    expected_version = None
                elif variant == "stale":
                    expected_version += 1
                elif variant == "incomplete":
                    WorkOrderClassification.objects.filter(pk=classification.pk).update(
                        report_source="",
                        reported_by=None,
                        reported_at=None,
                        observed_symptoms="",
                        event_classification="",
                        classified_by=None,
                        classified_at=None,
                    )
                elif variant == "excluded":
                    WorkOrderClassification.objects.filter(pk=classification.pk).update(
                        event_classification="excluded",
                        exclusion_reason="data_entry_error",
                    )
                original = self.transition_snapshot(work_order, details)

                with self.assertRaises(InvalidWorkOrderTransition):
                    transition_work_order(
                        work_order_id=work_order.pk,
                        to_status=WorkOrder.Status.CLOSED,
                        actor=self.foreman,
                        expected_state_version=work_order.state_version,
                        expected_repair_details_version=details.details_version,
                        expected_classification_version=expected_version,
                    )

                self.assertEqual(self.transition_snapshot(work_order, details), original)

    def test_return_edit_resubmit_requires_new_classification_version(self):
        work_order = self.create_repair_in_progress()
        details = self.populate_details(
            work_order,
            production_impact=RepairDetails.ProductionImpact.NOT_STOPPED,
            stopped_at=None,
            recovered_at=None,
        )
        classification = self.populate_classification(work_order)
        old_classification_version = classification.classification_version
        work_order = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
            expected_repair_details_version=details.details_version,
            expected_classification_version=classification.classification_version,
            execution_completed_at=self.completed_at,
        )
        work_order = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.foreman,
            expected_state_version=work_order.state_version,
            reason="classification needs revision",
        )
        classification = self.populate_classification(
            work_order,
            event_classification=(
                WorkOrderClassification.EventClassification.INSPECTION_RECTIFICATION
            ),
        )

        with self.assertRaises(InvalidWorkOrderTransition):
            transition_work_order(
                work_order_id=work_order.pk,
                to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
                actor=self.maintainer,
                expected_state_version=work_order.state_version,
                expected_repair_details_version=details.details_version,
                expected_classification_version=old_classification_version,
                execution_completed_at=self.completed_at,
            )

        result = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
            expected_repair_details_version=details.details_version,
            expected_classification_version=classification.classification_version,
            execution_completed_at=self.completed_at,
        )
        self.assertEqual(result.status, WorkOrder.Status.AWAITING_ACCEPTANCE)

    def test_classification_cannot_change_while_awaiting_acceptance_or_terminal(self):
        work_order = self.create_repair_in_progress()
        details = self.populate_details(work_order)
        classification = self.populate_classification(work_order)
        work_order = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
            expected_repair_details_version=details.details_version,
            expected_classification_version=classification.classification_version,
            execution_completed_at=self.completed_at,
        )

        for current_order in (work_order,):
            with self.assertRaises(InvalidWorkOrderClassification):
                self.populate_classification(current_order)

        work_order = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.CLOSED,
            actor=self.foreman,
            expected_state_version=work_order.state_version,
            expected_repair_details_version=details.details_version,
            expected_classification_version=classification.classification_version,
        )
        with self.assertRaises(InvalidWorkOrderClassification):
            self.populate_classification(work_order)

    def test_start_and_return_do_not_require_classification_version(self):
        work_order = create_work_order(
            asset=self.asset,
            order_type=WorkOrder.OrderType.REPAIR,
            actor=self.maintainer,
        )
        work_order = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
        )
        details = self.populate_details(work_order)
        classification = self.populate_classification(work_order)
        work_order = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
            expected_repair_details_version=details.details_version,
            expected_classification_version=classification.classification_version,
            execution_completed_at=self.completed_at,
        )

        result = transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.IN_PROGRESS,
            actor=self.foreman,
            expected_state_version=work_order.state_version,
            reason="return for revision",
        )

        self.assertEqual(result.status, WorkOrder.Status.IN_PROGRESS)

    def test_event_failure_rolls_back_state_when_classification_guard_passed(self):
        work_order = self.create_repair_in_progress()
        details = self.populate_details(work_order)
        classification = self.populate_classification(work_order)
        original = self.transition_snapshot(work_order, details)

        with patch(
            "apps.workorders.services.transitions.WorkOrderStateEvent.objects.create",
            side_effect=IntegrityError("forced event failure"),
        ):
            with self.assertRaises(IntegrityError):
                transition_work_order(
                    work_order_id=work_order.pk,
                    to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
                    actor=self.maintainer,
                    expected_state_version=work_order.state_version,
                    expected_repair_details_version=details.details_version,
                    expected_classification_version=(
                        classification.classification_version
                    ),
                    execution_completed_at=self.completed_at,
                )

        self.assertEqual(self.transition_snapshot(work_order, details), original)
