from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import ProtectedError
from django.test import TestCase, TransactionTestCase

from apps.maintenance import models
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.tests.test_asset_plan_applicability import ApplicabilityFixture
from apps.maintenance.tests.test_trigger_writes import WriteFixture


class StorageTests(ApplicabilityFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.review(Judgment(self.o, "applicable", "核对"))
        self.fields = dict(version=self.version, asset_uuid=self.asset.pk, draft_number=1,
                           review=models.ApplicabilityReview.objects.get(), review_number=1, number=1,
                           actor=self.peer, change_reason="核对", item_count=1)
        self.batch, = models.InspectionBatch._writer.bulk_create([models.InspectionBatch(**self.fields)])
        self.counter, = models.InspectionCounter._writer.bulk_create([models.InspectionCounter(version=self.version, number=1)])
        self.row_fields = dict(batch=self.batch, plan_item=self.operator, action="save",
                               judgment=models.ApplicabilityItem.objects.get(plan_item=self.operator),
                               parameters={"rule": "calendar", "frequency": "daily", "basis": "手册"}, origin=self.fields["review"])
        self.entry, = models.InspectionEntry._writer.bulk_create([models.InspectionEntry(**self.row_fields)])

    def test_counter_per_draft(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            models.InspectionCounter._writer.update(number=0)

    def test_constraints(self):
        invalid = [models.InspectionBatch(**(self.fields | changes))
                   for changes in ({}, dict(number=0), dict(number=2, draft_number=0),
                                   dict(number=2, item_count=0), dict(number=2, review_number=0))]
        invalid.extend([models.InspectionEntry(**self.row_fields),
                        models.InspectionEntry(**(self.row_fields | dict(plan_item=self.row, action="bad"))),
                        models.InspectionCounter(version=self.version, number=2)])
        for obj in invalid:
            with self.subTest(obj=obj), self.assertRaises(IntegrityError), transaction.atomic():
                type(obj)._writer.bulk_create([obj])

    def test_append_only(self):
        for obj in (self.entry, self.counter, self.batch):
            for action in (obj.save, obj.delete, type(obj).objects.all().delete,
                           lambda: type(obj).objects.update(pk=2), lambda: type(obj).objects.bulk_create([obj])):
                with self.assertRaises(ValidationError):
                    action()

    def test_protected_actor(self):
        with self.assertRaises(ProtectedError):
            self.peer.delete()
        with self.assertRaises(ProtectedError):
            models.InspectionBatch._writer.all().delete()


class MigrationTests(WriteFixture, TransactionTestCase):
    @staticmethod
    def latest():
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_upgrade_preserves_maintenance_history(self):
        self.write()
        self.addCleanup(self.latest)
        executor = MigrationExecutor(connection)
        old = [("maintenance", "0009_asset_plan_triggers")]
        executor.migrate(old)
        existing = executor.loader.project_state(old).apps.get_app_config("maintenance")
        before = {m._meta.label: list(m.objects.order_by("pk").values()) for m in existing.get_models()}
        self.assertEqual(len(before["maintenance.TriggerEntry"]), 1)
        tables = set(connection.introspection.table_names())
        MigrationExecutor(connection).migrate([("maintenance", "0010_operator_inspections")])
        self.assertEqual(set(connection.introspection.table_names()) - tables, {
            "maintenance_inspectioncounter", "maintenance_inspectionbatch", "maintenance_inspectionentry",
        })
        for label, rows in before.items():
            self.assertEqual(list(apps.get_model(label).objects.order_by("pk").values()), rows)
        for model in (models.InspectionBatch, models.InspectionEntry, models.InspectionCounter):
            self.assertFalse(model.objects.exists())
