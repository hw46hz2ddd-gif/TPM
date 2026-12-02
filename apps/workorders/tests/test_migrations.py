from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class RepairDetailsMigrationTests(TransactionTestCase):
    migrate_from = [("workorders", "0002_workorder_state_version")]
    migrate_to = [("workorders", "0003_repairdetails")]

    def setUp(self):
        super().setUp()
        self.addCleanup(self._restore_latest_migrations)
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)
        old_apps = executor.loader.project_state(self.migrate_from).apps

        Asset = old_apps.get_model("assets", "Asset")
        WorkOrder = old_apps.get_model("workorders", "WorkOrder")
        asset = Asset.objects.create(
            asset_code="Migration-Pump",
            asset_code_key="migration-pump",
            name="Migration pump",
            model="MP-1",
            location="Migration lab",
            commissioning_year=2024,
            owner_name="Li Wei",
        )
        self.order_ids = {
            order_type: WorkOrder.objects.create(
                asset=asset,
                order_type=order_type,
            ).pk
            for order_type in ("maintenance", "repair", "rectification")
        }

        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_to)
        self.apps = executor.loader.project_state(self.migrate_to).apps

    def _restore_latest_migrations(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_migration_backfills_only_existing_repair_orders(self):
        RepairDetails = self.apps.get_model("workorders", "RepairDetails")

        self.assertEqual(
            list(RepairDetails.objects.values_list("work_order_id", flat=True)),
            [self.order_ids["repair"]],
        )


class WorkOrderClassificationMigrationTests(TransactionTestCase):
    migrate_from = [("workorders", "0003_repairdetails")]
    migrate_to = [("workorders", "0004_workorderclassification")]

    def setUp(self):
        super().setUp()
        self.addCleanup(self._restore_latest_migrations)
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)
        old_apps = executor.loader.project_state(self.migrate_from).apps

        Asset = old_apps.get_model("assets", "Asset")
        WorkOrder = old_apps.get_model("workorders", "WorkOrder")
        asset = Asset.objects.create(
            asset_code="Classification-Migration-Pump",
            asset_code_key="classification-migration-pump",
            name="Classification migration pump",
            model="CMP-1",
            location="Migration lab",
            commissioning_year=2024,
            owner_name="Li Wei",
        )
        self.order_ids = {
            order_type: WorkOrder.objects.create(
                asset=asset,
                order_type=order_type,
            ).pk
            for order_type in ("maintenance", "repair", "rectification")
        }
        self.terminal_order_id = WorkOrder.objects.create(
            asset=asset,
            order_type="repair",
            status="withdrawn",
        ).pk

        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_to)
        self.apps = executor.loader.project_state(self.migrate_to).apps

    def _restore_latest_migrations(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_migration_backfills_reactive_orders_without_guessing_values(self):
        WorkOrderClassification = self.apps.get_model(
            "workorders", "WorkOrderClassification"
        )

        rows = {
            row.work_order_id: row
            for row in WorkOrderClassification.objects.order_by("work_order_id")
        }
        self.assertEqual(
            set(rows),
            {
                self.order_ids["repair"],
                self.order_ids["rectification"],
                self.terminal_order_id,
            },
        )
        self.assertNotIn(self.order_ids["maintenance"], rows)
        for row in rows.values():
            self.assertEqual(row.classification_version, 0)
            self.assertEqual(row.report_source, "")
            self.assertIsNone(row.reported_by_id)
            self.assertIsNone(row.reported_at)
            self.assertEqual(row.observed_symptoms, "")
            self.assertEqual(row.event_classification, "")
            self.assertEqual(row.exclusion_reason, "")
            self.assertEqual(row.exclusion_note, "")
            self.assertIsNone(row.duplicate_primary_id)
            self.assertIsNone(row.classified_by_id)
            self.assertIsNone(row.classified_at)
