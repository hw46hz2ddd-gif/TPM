from django.apps import apps
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from apps.maintenance.models import ApplicabilityItem, ApplicabilityReview
from apps.maintenance.tests.test_asset_plan_applicability import ApplicabilityFixture


class ApplicabilityMigrationTests(ApplicabilityFixture, TransactionTestCase):
    review_models = (ApplicabilityItem, ApplicabilityReview)

    @staticmethod
    def restore_latest():
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_upgrade_preserves_plans_without_inferring_reviews(self):
        self.addCleanup(self.restore_latest)
        executor = MigrationExecutor(connection)
        old = [("maintenance", "0006_asset_plan_drafts")]
        executor.migrate(old)
        old_apps = executor.loader.project_state(old).apps
        before = {
            model._meta.label: list(model.objects.order_by("pk").values())
            for model in old_apps.get_app_config("maintenance").get_models()
        }
        self.assertTrue(before["maintenance.TemplateDecision"])
        self.assertEqual(len(before["maintenance.PlanItem"]), 2)
        self.assertFalse({m._meta.db_table for m in self.review_models} & set(connection.introspection.table_names()))
        MigrationExecutor(connection).migrate([("maintenance", "0007_asset_plan_applicability")])
        self.asset.refresh_from_db()
        self.assertEqual(self.asset.asset_code, "A")
        for label, rows in before.items():
            self.assertEqual(list(apps.get_model(label).objects.order_by("pk").values()), rows, label)
        for model in self.review_models:
            self.assertFalse(model.objects.exists())
