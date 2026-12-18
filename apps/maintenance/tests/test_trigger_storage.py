from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import ProtectedError
from django.test import TestCase, TransactionTestCase

from apps.maintenance import models
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.tests.test_asset_plan_applicability import ApplicabilityFixture
from apps.maintenance.tests.test_exemption_writes import ExemptionFixture


class StorageTests(ApplicabilityFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.review(Judgment(self.m, "applicable", "核对"))
        self.fields = dict(version=self.version, asset_uuid=self.asset.pk, draft_number=1,
                           review=models.ApplicabilityReview.objects.get(), review_number=1, number=1,
                           actor=self.peer, change_reason="核对", item_count=1)
        self.batch, = models.TriggerBatch._writer.bulk_create([models.TriggerBatch(**self.fields)])
        self.counter, = models.TriggerCounter._writer.bulk_create([models.TriggerCounter(version=self.version, number=1)])
        self.row_fields = dict(batch=self.batch, plan_item=self.row, action="save",
                               judgment=models.ApplicabilityItem.objects.get(plan_item=self.row),
                               parameters={"basis": "手册"}, origin=self.fields["review"])
        self.entry, = models.TriggerEntry._writer.bulk_create([models.TriggerEntry(**self.row_fields)])

    def test_constraints(self):
        invalid = [models.TriggerBatch(**(self.fields | changes))
                   for changes in ({}, dict(number=0), dict(number=2, item_count=0), dict(number=2, review_number=0))]
        invalid.extend([models.TriggerEntry(**self.row_fields),
                        models.TriggerEntry(**(self.row_fields | dict(plan_item=self.operator, action="bad"))),
                        models.TriggerCounter(version=self.version, number=2)])
        for obj in invalid:
            with self.subTest(obj=obj), self.assertRaises(IntegrityError), transaction.atomic():
                type(obj)._writer.bulk_create([obj])
        with self.assertRaises(IntegrityError), transaction.atomic():
            models.TriggerCounter._writer.update(number=0)

    def test_protection(self):
        for obj in (self.entry, self.counter, self.batch):
            for action in (obj.save, obj.delete, type(obj).objects.all().delete,
                           lambda: type(obj).objects.update(pk=2), lambda: type(obj).objects.bulk_create([obj])):
                with self.assertRaises(ValidationError):
                    action()
        with self.assertRaises(ProtectedError):
            self.peer.delete()
        with self.assertRaises(ProtectedError):
            models.TriggerBatch._writer.all().delete()


class MigrationTests(ExemptionFixture, TransactionTestCase):
    @staticmethod
    def latest():
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_upgrade_preserves_reviews_and_exemptions(self):
        self.write()
        self.addCleanup(self.latest)
        executor = MigrationExecutor(connection)
        old = [("maintenance", "0008_asset_maintenance_exemption")]
        executor.migrate(old)
        existing = executor.loader.project_state(old).apps.get_app_config("maintenance")
        before = {m._meta.label: list(m.objects.order_by("pk").values()) for m in existing.get_models()}
        self.assertEqual(len(before["maintenance.ExemptionRecord"]), 1)
        tables = set(connection.introspection.table_names())
        MigrationExecutor(connection).migrate([("maintenance", "0009_asset_plan_triggers")])
        self.assertEqual(set(connection.introspection.table_names()) - tables, {
            "maintenance_triggercounter", "maintenance_triggerbatch", "maintenance_triggerentry",
        })
        for label, rows in before.items():
            self.assertEqual(list(apps.get_model(label).objects.order_by("pk").values()), rows)
        for model in (models.TriggerBatch, models.TriggerEntry, models.TriggerCounter):
            self.assertFalse(model.objects.exists())
