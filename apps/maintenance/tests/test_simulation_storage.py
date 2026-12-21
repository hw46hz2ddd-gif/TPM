from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import ProtectedError
from django.test import TestCase, TransactionTestCase

from apps.maintenance import models
from apps.maintenance.asset_maintenance_exemption import save_exemption
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_triggers import TriggerChange, save_triggers
from apps.maintenance.tests.inspection_fixtures import InspectionFixture
from apps.maintenance.tests.test_trigger_rules import TIME


class StorageTests(InspectionFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.assertTrue(hasattr(models, "PlanReviewRound"), "missing PlanReviewRound")
        self.head = dict(plan=self.version.plan, asset_uuid=self.asset.pk, number=1)
        self.fields = dict(self.head, version=self.version, draft_number=1, submitted_by=self.peer,
                           state="pending", payload={}, digest="0" * 64)
        self.row, = models.PlanReviewRound._writer.bulk_create([models.PlanReviewRound(**self.fields)])
        self.decision = dict(round=self.row, asset_uuid=self.asset.pk, number=1, actor=self.peer,
                             action="returned", note="请修订")

    def invalid(self, obj):
        with self.assertRaises(IntegrityError), transaction.atomic():
            type(obj)._writer.bulk_create([obj])

    def test_second_pending(self):
        for change in [dict(number=2), dict(state="returned"), dict(number=0, state="returned"),
                       dict(number=2, state="active"), dict(number=2, draft_number=0, state="checked")]:
            with self.subTest(change=change):
                self.invalid(models.PlanReviewRound(**(self.fields | change)))
        self.invalid(models.PlanReviewCounter(**dict(self.head, number=0)))
        models.PlanReviewCounter._writer.bulk_create([models.PlanReviewCounter(**self.head)])
        self.invalid(models.PlanReviewCounter(**dict(self.head, number=2)))

    def test_unique_decision(self):
        for change in [dict(action="approve"), dict(note=""), dict(number=0)]:
            self.invalid(models.PlanReviewDecision(**(self.decision | change)))
        models.PlanReviewDecision._writer.bulk_create([models.PlanReviewDecision(**self.decision)])
        self.invalid(models.PlanReviewDecision(**dict(self.decision, action="checked")))

    def test_direct_update(self):
        for row in (self.row, models.PlanReviewCounter(**self.head), models.PlanReviewDecision(**self.decision)):
            mgr = type(row).objects
            for action in (row.save, row.delete, mgr.create, mgr.all().delete, lambda: mgr.update(number=2),
                           lambda: mgr.bulk_create([row]), lambda: mgr.bulk_update([row], ["number"])):
                with self.assertRaises(ValidationError):
                    action()

    def test_save_base_cannot_create_or_rewrite_history(self):
        for model, fields in ((models.PlanReviewCounter, self.head), (models.PlanReviewDecision, self.decision),
                              (models.PlanReviewRound, dict(self.fields, number=2, state="returned"))):
            with self.subTest(model=model), transaction.atomic():
                with self.assertRaises(ValidationError):
                    model(**fields).save_base(force_insert=True)
                row, = model._writer.bulk_create([model(**fields)])
                row.number = 3
                with self.assertRaises(ValidationError):
                    row.save_base(update_fields=["number"])
                row.refresh_from_db()
                self.assertEqual(row.number, fields["number"])
                transaction.set_rollback(True)
        self.row.payload = {"replaced": True}
        with self.assertRaises(ValidationError):
            self.row.save_base(update_fields=["payload"])
        self.row.refresh_from_db()
        self.assertEqual(self.row.payload, {})

    def test_protected(self):
        with self.assertRaises(ProtectedError):
            self.peer.delete()
        with self.assertRaises(ProtectedError):
            models.AssetPlanVersion._writer.filter(pk=self.version.pk).delete()


class UpgradeTests(InspectionFixture, TransactionTestCase):
    @staticmethod
    def restore():
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_upgrade(self):
        self.applicable(self.m, self.o)
        save_triggers(self.asset.pk, draft_number=1, expected_review_number=1, expected_number=0,
                      changes=(TriggerChange(self.m, "save", TIME),), actor=self.actor, change_reason="手册")
        self.inspect_save(TriggerChange(self.o, "save", TIME))
        self.review(Judgment(self.m, "excluded", "已拆除"), expected_number=1)
        save_exemption(self.asset.pk, draft_number=1, expected_review_number=2, expected_number=0,
                       actor=self.peer, action="record", reason="无需维护", reference="X1", change_reason="核对")
        self.addCleanup(self.restore)
        old = [("maintenance", "0010_operator_inspections")]
        executor = MigrationExecutor(connection)
        self.assertIn(("maintenance", "0011_plan_simulation"), executor.loader.graph.nodes)
        executor.migrate(old)
        previous = executor.loader.project_state(old).apps.get_app_config("maintenance")
        before = {m._meta.label: list(m.objects.order_by("pk").values()) for m in previous.get_models()}
        MigrationExecutor(connection).migrate([("maintenance", "0011_plan_simulation")])
        after = {key: list(apps.get_model(key).objects.order_by("pk").values()) for key in before}
        new_counts = tuple(m.objects.count() for m in (
            models.PlanReviewCounter, models.PlanReviewRound, models.PlanReviewDecision))
        self.assertEqual((before == after, new_counts), (True, (0, 0, 0)))
