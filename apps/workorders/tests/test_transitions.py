from datetime import UTC, datetime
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

from apps.workorders.services.transitions import (
    InvalidWorkOrderTransition,
    create_work_order,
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

    def submit_order(self, work_order, *, completed_at):
        return transition_work_order(
            work_order_id=work_order.pk,
            to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
            actor=self.maintainer,
            expected_state_version=work_order.state_version,
            execution_completed_at=completed_at,
        )


class WorkOrderTransitionBehaviorTests(WorkOrderTransitionTestBase):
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

    def test_awaiting_acceptance_can_close_with_separate_acceptance_fields(self):
        completed_at = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
        accepted_at = datetime(2026, 12, 1, 10, 30, tzinfo=UTC)
        work_order = self.submit_order(
            self.start_order(self.create_pending_order()),
            completed_at=completed_at,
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
