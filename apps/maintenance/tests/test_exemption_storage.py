from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import ProtectedError
from django.test import TestCase, TransactionTestCase

from apps.maintenance import models
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.tests.test_asset_plan_applicability import ApplicabilityFixture


class StorageTests(ApplicabilityFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.review(Judgment(self.m, "excluded", "无此部件"))
        self.fields = dict(version=self.version, asset_uuid=self.asset.pk, draft_number=1,
                           review=models.ApplicabilityReview.objects.get(), review_number=1,
                           number=1, action="record", actor=self.peer, change_reason="核对",
                           reason="仅点检", reference="表 1")
        self.event, = models.ExemptionRecord._writer.bulk_create([models.ExemptionRecord(**self.fields)])
        self.counter, = models.ExemptionCounter._writer.bulk_create([
            models.ExemptionCounter(version=self.version, number=1)
        ])

    def test_constraints(self):
        for invalid in ({}, {"number": 0}, {"draft_number": 0}, {"review_number": 0},
                        {"review": None}, {"action": "correct"}, {"previous": self.event},
                        {"reason": ""}, {"reference": ""}, {"change_reason": ""},
                        {"number": 2}, {"number": 2, "previous": self.event, "action": "unknown"},
                        {"number": 2, "previous": self.event, "action": "withdraw"}):
            with self.subTest(invalid=invalid), self.assertRaises(IntegrityError), transaction.atomic():
                models.ExemptionRecord._writer.bulk_create([models.ExemptionRecord(**(self.fields | invalid))])
        with self.assertRaises(IntegrityError), transaction.atomic():
            models.ExemptionCounter._writer.bulk_create([models.ExemptionCounter(version=self.version, number=2)])
        with self.assertRaises(IntegrityError), transaction.atomic():
            models.ExemptionCounter._writer.update(number=0)

    def test_protection(self):
        for obj in (self.event, self.counter):
            manager = type(obj).objects
            for action in (obj.save, obj.delete, manager.create, manager.all().delete,
                           lambda: manager.bulk_create([obj]), lambda: manager.update(number=7),
                           lambda: manager.update_or_create(pk=obj.pk)):
                with self.assertRaises(ValidationError):
                    action()
        with self.assertRaises(ProtectedError):
            self.peer.delete()
        with self.assertRaises(ProtectedError):
            models.ApplicabilityReview._writer.all().delete()
        models.ExemptionRecord._writer.bulk_create([models.ExemptionRecord(
            **(self.fields | dict(previous=self.event, number=2, action="withdraw", reason="", reference=""))
        )])
        with self.assertRaises(ProtectedError):
            models.ExemptionRecord._writer.filter(pk=self.event.pk).delete()


class MigrationTests(ApplicabilityFixture, TransactionTestCase):
    @staticmethod
    def restore_latest():
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_upgrade_preserves_reviews(self):
        self.review(Judgment(self.m, "excluded", "无此部件"))
        self.addCleanup(self.restore_latest)
        executor = MigrationExecutor(connection)
        old = [("maintenance", "0007_asset_plan_applicability")]
        executor.migrate(old)
        old_apps = executor.loader.project_state(old).apps
        before = {model._meta.label: list(model.objects.order_by("pk").values())
                  for model in old_apps.get_app_config("maintenance").get_models()}
        self.assertEqual(len(before["maintenance.ApplicabilityItem"]), 2)
        tables = set(connection.introspection.table_names())
        MigrationExecutor(connection).migrate([("maintenance", "0008_asset_maintenance_exemption")])
        self.assertEqual(set(connection.introspection.table_names()) - tables,
                         {"maintenance_exemptioncounter", "maintenance_exemptionrecord"})
        for label, rows in before.items():
            self.assertEqual(list(apps.get_model(label).objects.order_by("pk").values()), rows, label)
        self.assertFalse(models.ExemptionRecord.objects.exists())
        self.assertFalse(models.ExemptionCounter.objects.exists())
