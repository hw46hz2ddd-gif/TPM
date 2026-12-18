from django.apps import apps
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from apps.maintenance.models import AssetPlan, AssetPlanVersion, AssetTask, PlanItem
from apps.maintenance.tests.test_asset_plan_selection import SelectionFixture


class DraftMigrationTests(SelectionFixture, TransactionTestCase):
    draft_models = (AssetPlan, AssetPlanVersion, AssetTask, PlanItem)

    @staticmethod
    def restore_latest():
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_upgrade_preserves_sources_without_inferred_plans(self):
        self.addCleanup(self.restore_latest)
        executor = MigrationExecutor(connection)
        old = [("maintenance", "0005_template_reviews")]
        executor.migrate(old)
        old_apps = executor.loader.project_state(old).apps
        before = {
            model._meta.label: list(model.objects.order_by("pk").values())
            for model in old_apps.get_app_config("maintenance").get_models()
        }
        self.assertTrue(before["maintenance.TemplateDecision"])
        self.assertTrue(before["maintenance.TemplateStep"])
        self.assertFalse({m._meta.db_table for m in self.draft_models} & set(connection.introspection.table_names()))
        MigrationExecutor(connection).migrate([("maintenance", "0006_asset_plan_drafts")])
        self.asset.refresh_from_db()
        self.assertEqual(self.asset.asset_code, "A")
        for label, rows in before.items():
            self.assertEqual(list(apps.get_model(label).objects.order_by("pk").values()), rows, label)
        for model in self.draft_models:
            self.assertFalse(model.objects.exists())
