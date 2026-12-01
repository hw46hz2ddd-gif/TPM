from datetime import UTC, datetime

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.assets.models import Asset
from apps.workorders.models import WorkOrder, WorkOrderStateEvent

try:
    from apps.workorders.services.transitions import (
        InvalidWorkOrderTransition,
        create_work_order,
    )
except ModuleNotFoundError:
    InvalidWorkOrderTransition = None
    create_work_order = None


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
