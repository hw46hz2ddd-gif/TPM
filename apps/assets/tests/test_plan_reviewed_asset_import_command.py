import io
import json
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError
from django.test import TestCase, override_settings

from apps.assets.management.commands import plan_reviewed_asset_import as command_module
from apps.assets.models import Asset, AssetApprovalImportRun, AssetApprovalSnapshot
from apps.assets.services.controlled_asset_import_plan import (
    assemble_controlled_asset_import_plan,
    build_controlled_asset_import_payload,
    parse_controlled_asset_import_plan,
)
from apps.assets.services.reviewed_asset_preflight import (
    preflight_reviewed_asset_workbook,
)
from apps.assets.tests.test_reviewed_asset_preflight import (
    approved_copy,
    remediation_workbook_bytes,
    with_macro_marker,
)


class PlanReviewedAssetImportCommandTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.pristine = self.directory / "pristine.xlsx"
        self.reviewed = self.directory / "reviewed.xlsx"
        self.manifest = self.directory / "manifest.json"
        self.output = self.directory / "plan.json"
        pristine = remediation_workbook_bytes()
        self.pristine.write_bytes(pristine)
        self.reviewed.write_bytes(approved_copy(pristine))
        with self.pristine.open("rb") as pristine_file, self.reviewed.open(
            "rb"
        ) as reviewed_file:
            result = preflight_reviewed_asset_workbook(
                pristine_file,
                reviewed_file,
                pristine_filename=self.pristine.name,
                reviewed_filename=self.reviewed.name,
            )
        self.manifest.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "pristine_sha256": result.pristine_sha256,
                    "reviewed_sha256": result.reviewed_sha256,
                    "approval_count": len(result.approvals),
                    "duplicate_group_count": result.duplicate_group_count,
                    "criticality_counts": dict(result.criticality_counts),
                    "blank_parent_count": result.blank_parent_count,
                    "blank_serial_count": result.blank_serial_count,
                    "environment_id": "test",
                    "database_name": "tpm_test",
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
            encoding="utf-8",
        )

    def counts(self):
        return (
            Asset.objects.count(),
            AssetApprovalSnapshot.objects.count(),
            AssetApprovalImportRun.objects.count(),
        )

    def call(self, **kwargs):
        return call_command(
            "plan_reviewed_asset_import",
            str(self.pristine),
            str(self.reviewed),
            str(self.manifest),
            str(self.output),
            **kwargs,
        )

    def test_command_creates_private_executable_plan_without_database_writes(self):
        stdout = io.StringIO()
        before = self.counts()

        def ready_planner(preflight, manifest, *, using="default"):
            self.assertEqual(using, "default")
            return assemble_controlled_asset_import_plan(
                manifest,
                build_controlled_asset_import_payload(preflight, manifest),
                asset_count_before=before[0],
                snapshot_count_before=before[1],
            )

        with patch.object(
            command_module,
            "plan_controlled_asset_import",
            ready_planner,
        ):
            self.call(stdout=stdout)

        plan = parse_controlled_asset_import_plan(self.output.read_bytes())
        self.assertTrue(plan.executable)
        self.assertEqual(stat.S_IMODE(self.output.stat().st_mode), 0o600)
        self.assertIn(plan.canonical_plan_digest, stdout.getvalue())
        self.assertIn(plan.artifact_authentication_tag, stdout.getvalue())
        self.assertIn("executable", stdout.getvalue())
        self.assertNotIn(plan.rows[0].name, stdout.getvalue())
        self.assertNotIn(plan.rows[0].review_note, stdout.getvalue())
        self.assertEqual(self.counts(), before)

    @override_settings(TPM_ENVIRONMENT_ID="wrong-environment")
    def test_blocked_command_installs_plan_then_returns_nonzero(self):
        before = self.counts()

        with self.assertRaisesRegex(CommandError, "blocked"):
            self.call()

        plan = parse_controlled_asset_import_plan(self.output.read_bytes())
        self.assertFalse(plan.executable)
        self.assertIn("environment_mismatch", {item.code for item in plan.conflicts})
        self.assertEqual(self.counts(), before)

    def test_missing_unsafe_or_malformed_input_creates_no_output(self):
        cases = []
        missing_pristine = self.directory / "missing.xlsx"
        cases.append((missing_pristine, self.reviewed, self.manifest))
        unsafe = self.directory / "unsafe.xlsx"
        unsafe.write_bytes(with_macro_marker(self.pristine.read_bytes()))
        cases.append((unsafe, self.reviewed, self.manifest))
        malformed = self.directory / "malformed.json"
        malformed.write_bytes(b'{"schema_version":1,"schema_version":1}')
        cases.append((self.pristine, self.reviewed, malformed))

        for index, (pristine, reviewed, manifest) in enumerate(cases):
            output = self.directory / f"blocked-{index}.json"
            with self.subTest(index=index), self.assertRaises(CommandError):
                call_command(
                    "plan_reviewed_asset_import",
                    str(pristine),
                    str(reviewed),
                    str(manifest),
                    str(output),
                )
            self.assertFalse(output.exists())

    def test_existing_or_failed_output_is_not_replaced(self):
        self.output.write_bytes(b"existing")
        with self.assertRaisesRegex(CommandError, "already exists"):
            self.call()
        self.assertEqual(self.output.read_bytes(), b"existing")

        self.output.unlink()
        with patch.object(
            command_module,
            "write_exclusive_private_output",
            side_effect=OSError("disk denied"),
        ), self.assertRaisesRegex(CommandError, "Cannot write"):
            self.call()
        self.assertFalse(self.output.exists())

    def test_errors_do_not_disclose_paths_or_database_details(self):
        missing = self.directory / "SECRET-missing.xlsx"
        with self.assertRaises(CommandError) as caught:
            call_command(
                "plan_reviewed_asset_import",
                str(missing),
                str(self.reviewed),
                str(self.manifest),
                str(self.output),
            )
        self.assertNotIn("SECRET", str(caught.exception))
        self.assertNotIn(str(self.directory), str(caught.exception))

        with patch.object(
            command_module,
            "plan_controlled_asset_import",
            side_effect=DatabaseError("SECRET database detail"),
        ), self.assertRaises(CommandError) as caught:
            self.call()
        self.assertNotIn("SECRET", str(caught.exception))
