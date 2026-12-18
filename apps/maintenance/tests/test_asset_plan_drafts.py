from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from apps.maintenance.models import AssetPlan, AssetPlanVersion, AssetTask, PlanItem
from apps.maintenance.tests.test_asset_plan_selection import SelectionFixture


class PlanSchemaTests(SelectionFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.plan, = AssetPlan._writer.bulk_create([AssetPlan(asset=self.asset)])
        self.fields = dict(plan=self.plan, catalog=self.catalog_a, review=self.first.review,
                           created_by=self.actor, reason="初稿")
        self.version, = AssetPlanVersion._writer.bulk_create([
            AssetPlanVersion(**self.fields, number=1, item_count=1)
        ])
        self.task, self.other = AssetTask._writer.bulk_create([
            AssetTask(asset=self.asset, task_key=key) for key in ("strasse", "001")
        ])
        self.item, = PlanItem._writer.bulk_create([
            PlanItem(version=self.version, task=self.task, template_item=self.first.items.get(position=1), position=1)
        ])

    def test_database_rejects_duplicate_keys_and_zeroes(self):
        daily = self.first.items.get(position=2)
        for invalid in (
            AssetPlan(asset=self.asset),
            AssetPlanVersion(**self.fields, number=1, item_count=1),
            AssetPlanVersion(**self.fields, number=0, item_count=1),
            AssetPlanVersion(**self.fields, number=2, item_count=0),
            AssetTask(asset=self.asset, task_key="strasse"),
            PlanItem(version=self.version, task=self.task, template_item=daily, position=2),
            PlanItem(version=self.version, task=self.other, template_item=daily, position=1),
            PlanItem(version=self.version, task=self.other, template_item=daily, position=0),
        ):
            with self.subTest(row=type(invalid).__name__), self.assertRaises(IntegrityError), transaction.atomic():
                type(invalid)._writer.bulk_create([invalid])

    def test_public_writes_and_deletion_are_blocked(self):
        for obj in (self.plan, self.version, self.task, self.item):
            manager = type(obj).objects
            for write in (obj.save, obj.delete, manager.create, manager.all().delete,
                          lambda: manager.bulk_create([obj]), lambda: manager.update(pk=obj.pk),
                          lambda: manager.update_or_create(pk=obj.pk)):
                with self.subTest(model=type(obj).__name__), self.assertRaises(ValidationError):
                    write()
        with self.assertRaises(ProtectedError):
            self.asset.delete()
        with self.assertRaises(ProtectedError):
            type(self.item.template_item)._writer.filter(pk=self.item.template_item_id).delete()
