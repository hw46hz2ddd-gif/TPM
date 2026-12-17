import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch

from django.core.management import call_command
from django.db import close_old_connections, connection, connections
from django.test import TransactionTestCase, override_settings

from apps.assets.models import Asset, AssetApprovalImportRun, AssetApprovalSnapshot
from apps.assets.services import controlled_asset_import_apply as apply_module
from apps.assets.services.controlled_asset_import_apply import (
    ControlledAssetImportError,
)
from apps.assets.services.controlled_asset_import_plan import (
    assemble_controlled_asset_import_plan,
    build_controlled_asset_import_payload,
    parse_controlled_asset_import_manifest,
    serialize_controlled_asset_import_plan,
)
from apps.assets.services.reviewed_asset_preflight import (
    preflight_reviewed_asset_workbook,
)
from apps.assets.tests.test_controlled_asset_import_apply import (
    apply_ready,
    postgres_inputs,
)
from apps.assets.tests.test_reviewed_asset_preflight import (
    approved_copy,
    remediation_workbook_bytes,
)


def configure_worker_connection():
    close_old_connections()
    with connections["default"].cursor() as cursor:
        cursor.execute("SET lock_timeout = '5s'")
        cursor.execute("SET statement_timeout = '10s'")


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrency coverage")
@override_settings(DEBUG=False, TPM_ENVIRONMENT_ID="test")
class ControlledAssetImportPostgreSQLTests(TransactionTestCase):
    def tearDown(self):
        close_old_connections()
        super().tearDown()

    def test_real_apply_command_commits_synthetic_plan(self):
        with TemporaryDirectory() as directory_name:
            directory = Path(directory_name)
            pristine_path = directory / "pristine.xlsx"
            reviewed_path = directory / "reviewed.xlsx"
            manifest_path = directory / "manifest.json"
            plan_path = directory / "plan.json"
            receipt_path = directory / "receipt.json"
            pristine = remediation_workbook_bytes()
            reviewed = approved_copy(pristine)
            pristine_path.write_bytes(pristine)
            reviewed_path.write_bytes(reviewed)
            with pristine_path.open("rb") as pristine_file, reviewed_path.open(
                "rb"
            ) as reviewed_file:
                preflight = preflight_reviewed_asset_workbook(
                    pristine_file,
                    reviewed_file,
                    pristine_filename=pristine_path.name,
                    reviewed_filename=reviewed_path.name,
                )
            manifest_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "pristine_sha256": preflight.pristine_sha256,
                        "reviewed_sha256": preflight.reviewed_sha256,
                        "approval_count": len(preflight.approvals),
                        "duplicate_group_count": preflight.duplicate_group_count,
                        "criticality_counts": dict(preflight.criticality_counts),
                        "blank_parent_count": preflight.blank_parent_count,
                        "blank_serial_count": preflight.blank_serial_count,
                        "environment_id": "test",
                        "database_name": connection.settings_dict["NAME"],
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                encoding="utf-8",
            )
            manifest = parse_controlled_asset_import_manifest(
                manifest_path.read_bytes()
            )
            plan = assemble_controlled_asset_import_plan(
                manifest,
                build_controlled_asset_import_payload(preflight, manifest),
                asset_count_before=0,
                snapshot_count_before=0,
            )
            plan_path.write_bytes(serialize_controlled_asset_import_plan(plan))
            stdout = io.StringIO()

            call_command(
                "apply_reviewed_asset_import",
                str(pristine_path),
                str(reviewed_path),
                str(manifest_path),
                str(plan_path),
                confirm_plan_digest=plan.canonical_plan_digest,
                confirm_artifact_tag=plan.artifact_authentication_tag,
                authorization_reference="CHG-SYNTHETIC",
                backup_reference="BACKUP-SYNTHETIC",
                software_revision="revision-synthetic",
                stdout=stdout,
            )

            run = AssetApprovalImportRun.objects.get()
            call_command(
                "export_reviewed_asset_import_receipt",
                str(run.pk),
                str(receipt_path),
                stdout=io.StringIO(),
            )
            receipt = json.loads(receipt_path.read_bytes())

        self.assertEqual(run.plan_digest, plan.canonical_plan_digest)
        self.assertEqual(Asset.objects.count(), len(plan.rows))
        self.assertEqual(AssetApprovalSnapshot.objects.count(), len(plan.rows))
        self.assertEqual(run.approval_snapshots.count(), len(plan.rows))
        self.assertIn(str(run.id), stdout.getvalue())
        self.assertNotIn(plan.rows[0].name, stdout.getvalue())
        self.assertNotIn(plan.rows[0].review_note, stdout.getvalue())
        self.assertEqual(receipt["run_id"], str(run.pk))
        self.assertEqual(
            receipt["ordered_asset_id_digest"],
            plan.ordered_asset_id_digest,
        )

    def test_concurrent_same_plan_serializes_to_one_commit(self):
        result, manifest, plan = postgres_inputs()
        barrier = threading.Barrier(2)

        def attempt():
            configure_worker_connection()
            try:
                barrier.wait(timeout=5)
                try:
                    run = apply_ready(result, manifest, plan)
                    return ("committed", str(run.pk))
                except ControlledAssetImportError as error:
                    return ("blocked", error.code)
            finally:
                connections["default"].close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = [
                future.result(timeout=15)
                for future in (executor.submit(attempt), executor.submit(attempt))
            ]

        self.assertEqual([kind for kind, _value in outcomes].count("committed"), 1)
        self.assertEqual([kind for kind, _value in outcomes].count("blocked"), 1)
        blocked_code = next(value for kind, value in outcomes if kind == "blocked")
        self.assertIn(blocked_code, {"prior_plan", "prior_hash_pair"})
        self.assertEqual(AssetApprovalImportRun.objects.count(), 1)
        self.assertEqual(Asset.objects.count(), len(plan.rows))
        self.assertEqual(AssetApprovalSnapshot.objects.count(), len(plan.rows))

    def test_unrelated_writer_waits_for_import_lock_then_succeeds(self):
        result, manifest, plan = postgres_inputs()
        lock_held = threading.Event()
        release_import = threading.Event()
        writer_done = threading.Event()
        real_bulk_create = apply_module._bulk_create_assets

        def paused_bulk_create(assets, *, using, batch_size):
            lock_held.set()
            if not release_import.wait(timeout=5):
                raise RuntimeError("test did not release import")
            return real_bulk_create(assets, using=using, batch_size=batch_size)

        def run_import():
            configure_worker_connection()
            try:
                return apply_ready(result, manifest, plan)
            finally:
                connections["default"].close()

        def create_unrelated():
            configure_worker_connection()
            try:
                asset = Asset.objects.create(
                    asset_code="Unrelated-Concurrent",
                    name="Unrelated concurrent asset",
                    model="UC-1",
                    location="Room U",
                    commissioning_year=2025,
                    owner_name="Unrelated Owner",
                )
                return asset.pk
            finally:
                writer_done.set()
                connections["default"].close()

        with patch.object(apply_module, "_bulk_create_assets", paused_bulk_create):
            with ThreadPoolExecutor(max_workers=2) as executor:
                import_future = executor.submit(run_import)
                self.assertTrue(lock_held.wait(timeout=5))
                writer_future = executor.submit(create_unrelated)
                self.assertFalse(writer_done.wait(timeout=0.2))
                release_import.set()
                run = import_future.result(timeout=10)
                unrelated_id = writer_future.result(timeout=10)

        self.assertTrue(Asset.objects.filter(pk=unrelated_id).exists())
        self.assertEqual(run.asset_count_after, len(plan.rows))
        self.assertEqual(Asset.objects.count(), len(plan.rows) + 1)
        self.assertEqual(run.approval_snapshots.count(), len(plan.rows))
        self.assertFalse(
            AssetApprovalSnapshot.objects.filter(asset_id=unrelated_id).exists()
        )
