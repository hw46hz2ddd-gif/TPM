import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError
from django.test import TestCase

from apps.assets.management.commands import (
    export_reviewed_asset_import_receipt as command_module,
)
from apps.assets.models import Asset, AssetApprovalImportRun, AssetApprovalSnapshot
from apps.assets.services.controlled_asset_import_receipt import (
    build_controlled_asset_import_receipt,
)
from apps.assets.tests.test_controlled_asset_import_receipt import (
    create_receipt_fixture,
)


class MismatchedReceiptExportTests(TestCase):
    def test_wrong_snapshot_uuid_leaves_no_receipt_or_temporary_file(self):
        run, asset, _plan = create_receipt_fixture(asset_id=uuid4())
        with TemporaryDirectory() as directory:
            output = Path(directory) / "receipt.json"
            with self.assertRaises(CommandError) as caught:
                call_command("export_reviewed_asset_import_receipt", str(run.pk), str(output))
            self.assertNotIn(str(asset.pk), str(caught.exception))
            self.assertEqual(list(output.parent.iterdir()), [])
        self.assertEqual(run.approval_snapshots.get().asset_id, asset.pk)


class ExportReviewedAssetImportReceiptCommandTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.output = self.directory / "receipt.json"
        self.run, _asset, _plan = create_receipt_fixture()

    def counts(self):
        return (
            Asset.objects.count(),
            AssetApprovalSnapshot.objects.count(),
            AssetApprovalImportRun.objects.count(),
        )

    def test_command_exports_private_canonical_receipt_without_mutation(self):
        before = self.counts()

        call_command(
            "export_reviewed_asset_import_receipt",
            str(self.run.pk),
            str(self.output),
        )

        self.assertEqual(
            self.output.read_bytes(),
            build_controlled_asset_import_receipt(self.run.pk),
        )
        self.assertEqual(stat.S_IMODE(self.output.stat().st_mode), 0o600)
        self.assertEqual(self.counts(), before)

    def test_unknown_run_existing_output_and_write_failure_are_safe(self):
        unknown_output = self.directory / "unknown.json"
        with self.assertRaises(CommandError):
            call_command(
                "export_reviewed_asset_import_receipt",
                str(uuid4()),
                str(unknown_output),
            )
        self.assertFalse(unknown_output.exists())

        self.output.write_bytes(b"existing")
        with self.assertRaisesRegex(CommandError, "already exists"):
            call_command(
                "export_reviewed_asset_import_receipt",
                str(self.run.pk),
                str(self.output),
            )
        self.assertEqual(self.output.read_bytes(), b"existing")

        self.output.unlink()
        with patch.object(
            command_module,
            "write_exclusive_private_output",
            side_effect=OSError("disk denied"),
        ), self.assertRaisesRegex(CommandError, "Cannot write"):
            call_command(
                "export_reviewed_asset_import_receipt",
                str(self.run.pk),
                str(self.output),
            )
        self.assertFalse(self.output.exists())

    def test_errors_do_not_disclose_database_or_output_details(self):
        secret_output = self.directory / "SECRET-receipt.json"
        with patch.object(
            command_module,
            "build_controlled_asset_import_receipt",
            side_effect=DatabaseError("SECRET database detail"),
        ), self.assertRaises(CommandError) as caught:
            call_command(
                "export_reviewed_asset_import_receipt",
                str(self.run.pk),
                str(secret_output),
            )
        self.assertNotIn("SECRET", str(caught.exception))
        self.assertNotIn(str(self.directory), str(caught.exception))
