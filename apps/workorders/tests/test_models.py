import uuid

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.utils import timezone

from apps.assets.models import Asset

try:
    from apps.workorders.models import WorkOrder, WorkOrderStateEvent
except ModuleNotFoundError:
    WorkOrder = None
    WorkOrderStateEvent = None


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
