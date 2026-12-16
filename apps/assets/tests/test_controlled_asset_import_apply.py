from dataclasses import replace
from unittest import skipUnless
from unittest.mock import patch

from django.db import connection, transaction
from django.test import TestCase, TransactionTestCase, override_settings

from apps.assets.models import Asset, AssetApprovalImportRun, AssetApprovalSnapshot
from apps.assets.services import controlled_asset_import_apply as apply_module
from apps.assets.services.controlled_asset_import_apply import (
    ControlledAssetImportError,
    apply_controlled_asset_import,
)
from apps.assets.services.controlled_asset_import_plan import (
    ControlledAssetImportConflict,
    assemble_controlled_asset_import_plan,
    build_controlled_asset_import_payload,
)
from apps.assets.tests.test_controlled_asset_import_plan import (
    approval,
    create_asset,
    create_snapshot,
    manifest_for,
    preflight,
)


def ready_inputs():
    result = preflight(approval("Pump"))
    manifest = manifest_for(result)
    manifest = replace(
        manifest,
        environment_id="test",
        database_name="tpm_test",
    )
    plan = assemble_controlled_asset_import_plan(
        manifest,
        build_controlled_asset_import_payload(result, manifest),
        asset_count_before=0,
        snapshot_count_before=0,
    )
    return result, manifest, plan


def apply_ready(result, manifest, plan, **overrides):
    values = {
        "preflight": result,
        "manifest": manifest,
        "supplied_plan": plan,
        "confirmed_plan_digest": plan.canonical_plan_digest,
        "confirmed_artifact_authentication_tag": plan.artifact_authentication_tag,
        "authorization_reference": "CHG-1",
        "backup_reference": "BACKUP-1",
        "software_revision": "revision-1",
    }
    values.update(overrides)
    return apply_controlled_asset_import(**values)


class ControlledAssetImportGateTests(TestCase):
    def test_live_conflict_reports_every_conflicting_identifier_and_rule(self):
        _result, _manifest, plan = ready_inputs()
        blocked = replace(
            plan,
            conflicts=(
                ControlledAssetImportConflict(
                    "asset_id_overlap", "批准 Asset ID 已存在：pump-a"
                ),
                ControlledAssetImportConflict(
                    "asset_uuid_overlap",
                    "计划资产 UUID 已存在：11111111-1111-4111-8111-111111111111",
                ),
            ),
            executable=False,
        )

        with self.assertRaises(ControlledAssetImportError) as caught:
            apply_module._raise_live_conflict(blocked)

        self.assertEqual(caught.exception.code, "asset_id_overlap")
        message = str(caught.exception)
        self.assertIn("pump-a", message)
        self.assertIn("11111111-1111-4111-8111-111111111111", message)

    def assert_error(self, code, result, manifest, plan, **overrides):
        before = (
            Asset.objects.count(),
            AssetApprovalSnapshot.objects.count(),
            AssetApprovalImportRun.objects.count(),
        )
        with self.assertRaises(ControlledAssetImportError) as caught:
            apply_ready(result, manifest, plan, **overrides)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(
            (
                Asset.objects.count(),
                AssetApprovalSnapshot.objects.count(),
                AssetApprovalImportRun.objects.count(),
            ),
            before,
        )

    def test_apply_rejects_debug_mode_before_writes(self):
        result, manifest, plan = ready_inputs()

        with override_settings(DEBUG=True, TPM_ENVIRONMENT_ID="test"):
            self.assert_error("debug_enabled", result, manifest, plan)

    @skipUnless(connection.vendor == "sqlite", "SQLite vendor guard coverage")
    def test_apply_rejects_sqlite_without_bypassing_vendor_guard(self):
        result, manifest, plan = ready_inputs()

        with override_settings(DEBUG=False, TPM_ENVIRONMENT_ID="test"):
            self.assert_error("database_vendor", result, manifest, plan)

    def test_apply_rejects_missing_reference_invalid_or_mismatched_digest(self):
        result, manifest, plan = ready_inputs()
        with override_settings(DEBUG=False, TPM_ENVIRONMENT_ID="test"):
            for field_name in (
                "authorization_reference",
                "backup_reference",
                "software_revision",
            ):
                with self.subTest(field=field_name):
                    self.assert_error(
                        "reference_missing",
                        result,
                        manifest,
                        plan,
                        **{field_name: "  "},
                    )
            self.assert_error(
                "digest_invalid",
                result,
                manifest,
                plan,
                confirmed_plan_digest="A" * 64,
            )
            self.assert_error(
                "digest_mismatch",
                result,
                manifest,
                plan,
                confirmed_plan_digest="0" * 64,
            )
            self.assert_error(
                "artifact_tag_mismatch",
                result,
                manifest,
                plan,
                confirmed_artifact_authentication_tag="0" * 64,
            )

    def test_apply_rejects_blocked_or_changed_plan(self):
        result, manifest, plan = ready_inputs()
        blocked = replace(
            plan,
            conflicts=(ControlledAssetImportConflict("blocked", "blocked"),),
            executable=False,
        )
        changed_result = preflight(approval("Changed"))

        with override_settings(DEBUG=False, TPM_ENVIRONMENT_ID="test"):
            self.assert_error("plan_blocked", result, manifest, blocked)
            self.assert_error("plan_changed", changed_result, manifest, plan)

    def test_apply_rejects_wrong_environment_missing_migration_and_database(self):
        result, manifest, plan = ready_inputs()
        with override_settings(DEBUG=False, TPM_ENVIRONMENT_ID="wrong"):
            self.assert_error("environment_mismatch", result, manifest, plan)

        with override_settings(DEBUG=False, TPM_ENVIRONMENT_ID="test"), patch(
            "apps.assets.services.controlled_asset_import_apply._connection_vendor",
            return_value="postgresql",
        ), patch(
            "apps.assets.services.controlled_asset_import_apply._required_migration_is_applied",
            return_value=False,
        ):
            self.assert_error("migration_missing", result, manifest, plan)

        with override_settings(DEBUG=False, TPM_ENVIRONMENT_ID="test"), patch(
            "apps.assets.services.controlled_asset_import_apply._connection_vendor",
            return_value="postgresql",
        ), patch(
            "apps.assets.services.controlled_asset_import_apply._required_migration_is_applied",
            return_value=True,
        ), patch(
            "apps.assets.services.controlled_asset_import_apply._current_database_name",
            return_value="wrong_database",
        ):
            self.assert_error("database_name_mismatch", result, manifest, plan)


def postgres_inputs():
    parent = approval("Parent")
    child = approval(
        "Child",
        row_number=3,
        parent_asset_code="parent",
        name="Child pump",
        model="C-2",
        manufacturer="Child Works",
        serial_number="SN-CHILD",
        commissioning_year=2024,
        criticality="B",
        owner_name="Wang",
        location="Room 2",
        description="Child description",
        model_mark="Child mark",
        production_line="Line B",
        process="Assembly",
        review_note="Child reviewed",
    )
    result = preflight(child, parent)
    manifest = replace(
        manifest_for(result),
        environment_id="test",
        database_name=connection.settings_dict["NAME"],
    )
    plan = assemble_controlled_asset_import_plan(
        manifest,
        build_controlled_asset_import_payload(result, manifest),
        asset_count_before=Asset.objects.count(),
        snapshot_count_before=AssetApprovalSnapshot.objects.count(),
    )
    return result, manifest, plan


@skipUnless(connection.vendor == "postgresql", "PostgreSQL transaction coverage")
@override_settings(DEBUG=False, TPM_ENVIRONMENT_ID="test")
class ControlledAssetImportTransactionTests(TransactionTestCase):
    reset_sequences = True

    def test_apply_creates_exact_assets_snapshots_and_run(self):
        unrelated = create_asset("Unrelated")
        create_snapshot(unrelated)
        result, manifest, plan = postgres_inputs()

        run = apply_ready(result, manifest, plan)

        self.assertEqual(Asset.objects.count(), 3)
        self.assertEqual(AssetApprovalSnapshot.objects.count(), 3)
        self.assertEqual(AssetApprovalImportRun.objects.count(), 1)
        self.assertEqual(run.asset_count_before, 1)
        self.assertEqual(run.asset_count_after, 3)
        self.assertEqual(run.snapshot_count_before, 1)
        self.assertEqual(run.snapshot_count_after, 3)
        self.assertEqual(run.created_asset_count, 2)
        self.assertEqual(run.created_snapshot_count, 2)
        self.assertEqual(run.plan_digest, plan.canonical_plan_digest)
        self.assertEqual(run.ordered_asset_id_digest, plan.ordered_asset_id_digest)

        parent = Asset.objects.get(asset_code_key="parent")
        child = Asset.objects.get(asset_code_key="child")
        self.assertIsNone(parent.parent_id)
        self.assertEqual(child.parent_id, parent.pk)
        self.assertEqual(child.name, "Child pump")
        self.assertEqual(child.model, "C-2")
        self.assertEqual(child.manufacturer, "Child Works")
        self.assertEqual(child.serial_number, "SN-CHILD")
        self.assertEqual(child.criticality, "B")
        self.assertEqual(child.owner_name, "Wang")
        self.assertEqual(child.location, "Room 2")
        self.assertEqual(child.description, "Child description")
        self.assertEqual(child.model_mark, "Child mark")
        self.assertEqual(child.production_line, "Line B")
        self.assertEqual(child.process, "Assembly")

        imported_snapshots = AssetApprovalSnapshot.objects.filter(import_run=run)
        self.assertEqual(imported_snapshots.count(), 2)
        child_snapshot = imported_snapshots.get(asset=child)
        self.assertEqual(child_snapshot.pristine_sha256, manifest.pristine_sha256)
        self.assertEqual(child_snapshot.reviewed_sha256, manifest.reviewed_sha256)
        self.assertEqual(child_snapshot.review_note, "Child reviewed")
        self.assertEqual(
            child_snapshot.approved_values["values"][0],
            {"type": "string", "value": "Child"},
        )
        self.assertIsNone(unrelated.approval_snapshot.import_run_id)

        with self.assertRaises(ControlledAssetImportError) as caught:
            apply_ready(result, manifest, plan)
        self.assertIn(caught.exception.code, {"prior_plan", "prior_hash_pair"})
        self.assertEqual(AssetApprovalImportRun.objects.count(), 1)

    def test_apply_rolls_back_at_each_write_boundary(self):
        result, manifest, plan = postgres_inputs()

        def fail_after_partial_assets(assets, *, using, batch_size):
            Asset.objects.using(using).bulk_create(assets[:1], batch_size=batch_size)
            raise RuntimeError("asset boundary")

        real_create_run = apply_module._create_import_run

        def fail_after_run(*args, **kwargs):
            real_create_run(*args, **kwargs)
            raise RuntimeError("run boundary")

        def fail_after_partial_snapshots(snapshots, *, using, batch_size):
            AssetApprovalSnapshot.objects.using(using).bulk_create(
                snapshots[:1], batch_size=batch_size
            )
            raise RuntimeError("snapshot boundary")

        cases = (
            ("assets", "_bulk_create_assets", fail_after_partial_assets),
            ("run", "_create_import_run", fail_after_run),
            ("snapshots", "_bulk_create_snapshots", fail_after_partial_snapshots),
            (
                "verification",
                "_verify_imported_state",
                lambda *args, **kwargs: (_ for _ in ()).throw(
                    RuntimeError("verification boundary")
                ),
            ),
        )
        for name, target, side_effect in cases:
            with self.subTest(boundary=name), patch.object(
                apply_module,
                target,
                side_effect=side_effect,
            ), self.assertRaises(RuntimeError):
                apply_ready(result, manifest, plan)
            self.assertEqual(Asset.objects.count(), 0)
            self.assertEqual(AssetApprovalSnapshot.objects.count(), 0)
            self.assertEqual(AssetApprovalImportRun.objects.count(), 0)

    def test_apply_rejects_an_outer_transaction(self):
        result, manifest, plan = postgres_inputs()

        with transaction.atomic(), self.assertRaises(ControlledAssetImportError) as caught:
            apply_ready(result, manifest, plan)

        self.assertEqual(caught.exception.code, "transaction_nested")
        self.assertEqual(Asset.objects.count(), 0)

    def test_object_preparation_does_not_query_the_default_alias(self):
        _result, _manifest, plan = postgres_inputs()

        with self.assertNumQueries(0):
            apply_module._prepare_objects(plan)
