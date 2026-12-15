from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class AssetFullFidelityMigrationTests(TransactionTestCase):
    migrate_from = [
        ("assets", "0002_asset_import_batch"),
        ("workorders", "0004_workorderclassification"),
    ]
    migrate_to = [
        ("assets", "0003_asset_full_fidelity"),
        ("workorders", "0004_workorderclassification"),
    ]

    def setUp(self):
        super().setUp()
        self.addCleanup(self._restore_latest_migrations)
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)
        old_apps = executor.loader.project_state(self.migrate_from).apps
        self.old_apps = old_apps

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
            production_line="Line A",
            process="Cooling",
            manufacturer="Factory Works",
        )
        self.asset_id = asset.pk
        self.order_id = WorkOrder.objects.create(
            asset=asset,
            order_type="maintenance",
        ).pk

        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_to)
        self.apps = executor.loader.project_state(self.migrate_to).apps

    def _restore_latest_migrations(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_forward_migration_preserves_existing_asset_without_backfill(self):
        Asset = self.apps.get_model("assets", "Asset")
        AssetApprovalSnapshot = self.apps.get_model(
            "assets", "AssetApprovalSnapshot"
        )
        WorkOrder = self.apps.get_model("workorders", "WorkOrder")

        asset = Asset.objects.get(pk=self.asset_id)
        self.assertEqual(asset.asset_code, "Migration-Pump")
        self.assertEqual(asset.asset_code_key, "migration-pump")
        self.assertEqual(asset.name, "Migration pump")
        self.assertEqual(asset.model, "MP-1")
        self.assertEqual(asset.location, "Migration lab")
        self.assertEqual(asset.commissioning_year, 2024)
        self.assertEqual(asset.owner_name, "Li Wei")
        self.assertEqual(asset.production_line, "Line A")
        self.assertEqual(asset.process, "Cooling")
        self.assertEqual(asset.manufacturer, "Factory Works")
        self.assertIsNone(asset.parent_id)
        self.assertEqual(asset.serial_number, "")
        self.assertEqual(asset.criticality, "")
        self.assertEqual(asset.commissioning_value, "")
        self.assertEqual(asset.description, "")
        self.assertEqual(asset.model_mark, "")
        self.assertEqual(AssetApprovalSnapshot.objects.count(), 0)
        self.assertEqual(
            WorkOrder.objects.get(pk=self.order_id).asset_id,
            self.asset_id,
        )

    def test_old_asset_writer_must_be_drained_before_schema_migration(self):
        OldAsset = self.old_apps.get_model("assets", "Asset")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                OldAsset.objects.create(
                    asset_code="Old-Writer",
                    asset_code_key="old-writer",
                    name="Old writer pump",
                    model="OW-1",
                    location="Migration lab",
                    commissioning_year=2024,
                    owner_name="Li Wei",
                    production_line="Line A",
                    process="Cooling",
                    manufacturer="Factory Works",
                )


class ControlledAssetImportMigrationTests(TransactionTestCase):
    migrate_from = [
        ("assets", "0003_asset_full_fidelity"),
        ("workorders", "0004_workorderclassification"),
    ]
    migrate_to = [
        ("assets", "0004_controlled_asset_import"),
        ("workorders", "0004_workorderclassification"),
    ]

    def setUp(self):
        super().setUp()
        self.addCleanup(self._restore_latest_migrations)
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)
        old_apps = executor.loader.project_state(self.migrate_from).apps

        Asset = old_apps.get_model("assets", "Asset")
        AssetApprovalSnapshot = old_apps.get_model(
            "assets", "AssetApprovalSnapshot"
        )
        asset = Asset.objects.create(
            asset_code="Migration-Approved-Pump",
            asset_code_key="migration-approved-pump",
            name="Migration approved pump",
            model="MAP-1",
            location="Migration lab",
            commissioning_year=2024,
            owner_name="Li Wei",
        )
        AssetApprovalSnapshot.objects.create(
            asset=asset,
            schema_version=1,
            pristine_sha256="a" * 64,
            reviewed_sha256="b" * 64,
            review_row_number=2,
            source_row_numbers=[2],
            was_duplicate=False,
            approved_values={"headers": [], "values": []},
            review_note="",
        )
        self.asset_id = asset.pk

        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_to)
        self.apps = executor.loader.project_state(self.migrate_to).apps

    def _restore_latest_migrations(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_forward_migration_preserves_rows_without_import_run_backfill(self):
        Asset = self.apps.get_model("assets", "Asset")
        AssetApprovalSnapshot = self.apps.get_model(
            "assets", "AssetApprovalSnapshot"
        )
        AssetApprovalImportRun = self.apps.get_model(
            "assets", "AssetApprovalImportRun"
        )

        asset = Asset.objects.get(pk=self.asset_id)
        snapshot = AssetApprovalSnapshot.objects.get(asset_id=self.asset_id)
        self.assertEqual(asset.asset_code, "Migration-Approved-Pump")
        self.assertIsNone(snapshot.import_run_id)
        self.assertEqual(AssetApprovalImportRun.objects.count(), 0)
