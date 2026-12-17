import io
import json
import uuid
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError
from django.test import TestCase

from apps.assets.management.commands import apply_reviewed_asset_import as command_module
from apps.assets.models import Asset, AssetApprovalImportRun, AssetApprovalSnapshot
from apps.assets.services.controlled_asset_import_apply import ControlledAssetImportError
from apps.assets.services.controlled_asset_import_plan import (
    ControlledAssetImportConflict,
    assemble_controlled_asset_import_plan,
    build_controlled_asset_import_payload,
    parse_controlled_asset_import_manifest,
    serialize_controlled_asset_import_plan,
)
from apps.assets.services.reviewed_asset_preflight import preflight_reviewed_asset_workbook
from apps.assets.tests.test_reviewed_asset_preflight import (
    approved_copy,
    remediation_workbook_bytes,
)


class ApplyReviewedAssetImportCommandTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.pristine = self.directory / "pristine.xlsx"
        self.reviewed = self.directory / "reviewed.xlsx"
        self.manifest_path = self.directory / "manifest.json"
        self.plan_path = self.directory / "plan.json"
        pristine = remediation_workbook_bytes()
        self.pristine.write_bytes(pristine)
        self.reviewed.write_bytes(approved_copy(pristine))
        with self.pristine.open("rb") as pristine_file, self.reviewed.open(
            "rb"
        ) as reviewed_file:
            self.preflight = preflight_reviewed_asset_workbook(
                pristine_file,
                reviewed_file,
                pristine_filename=self.pristine.name,
                reviewed_filename=self.reviewed.name,
            )
        manifest_value = {
            "schema_version": 1,
            "pristine_sha256": self.preflight.pristine_sha256,
            "reviewed_sha256": self.preflight.reviewed_sha256,
            "approval_count": len(self.preflight.approvals),
            "duplicate_group_count": self.preflight.duplicate_group_count,
            "criticality_counts": dict(self.preflight.criticality_counts),
            "blank_parent_count": self.preflight.blank_parent_count,
            "blank_serial_count": self.preflight.blank_serial_count,
            "environment_id": "test",
            "database_name": "tpm_test",
        }
        self.manifest_path.write_text(
            json.dumps(manifest_value, sort_keys=True, separators=(",", ":")),
            encoding="utf-8",
        )
        self.manifest = parse_controlled_asset_import_manifest(
            self.manifest_path.read_bytes()
        )
        self.plan = assemble_controlled_asset_import_plan(
            self.manifest,
            build_controlled_asset_import_payload(self.preflight, self.manifest),
            asset_count_before=0,
            snapshot_count_before=0,
        )
        self.plan_path.write_bytes(serialize_controlled_asset_import_plan(self.plan))

    def counts(self):
        return (
            Asset.objects.count(),
            AssetApprovalSnapshot.objects.count(),
            AssetApprovalImportRun.objects.count(),
        )

    def call(self, **kwargs):
        values = {
            "confirm_plan_digest": self.plan.canonical_plan_digest,
            "confirm_artifact_tag": self.plan.artifact_authentication_tag,
            "authorization_reference": "CHG-1",
            "backup_reference": "BACKUP-1",
            "software_revision": "revision-1",
        }
        values.update(kwargs)
        return call_command(
            "apply_reviewed_asset_import",
            str(self.pristine),
            str(self.reviewed),
            str(self.manifest_path),
            str(self.plan_path),
            **values,
        )

    def test_command_recomputes_preflight_and_prints_only_success_metadata(self):
        stdout = io.StringIO()
        before = self.counts()
        run_id = uuid.UUID("11111111-1111-4111-8111-111111111111")

        def successful_apply(**kwargs):
            self.assertEqual(kwargs["preflight"].reviewed_sha256, self.preflight.reviewed_sha256)
            self.assertEqual(kwargs["manifest"], self.manifest)
            self.assertEqual(kwargs["supplied_plan"], self.plan)
            self.assertEqual(kwargs["confirmed_plan_digest"], self.plan.canonical_plan_digest)
            self.assertEqual(
                kwargs["confirmed_artifact_authentication_tag"],
                self.plan.artifact_authentication_tag,
            )
            self.assertEqual(kwargs["authorization_reference"], "CHG-1")
            self.assertEqual(kwargs["backup_reference"], "BACKUP-1")
            self.assertEqual(kwargs["software_revision"], "revision-1")
            return SimpleNamespace(
                id=run_id,
                plan_digest=self.plan.canonical_plan_digest,
                created_asset_count=len(self.plan.rows),
                created_snapshot_count=len(self.plan.rows),
            )

        with patch.object(
            command_module,
            "apply_controlled_asset_import",
            successful_apply,
        ):
            self.call(stdout=stdout)

        output = stdout.getvalue()
        self.assertIn(str(run_id), output)
        self.assertIn(self.plan.canonical_plan_digest, output)
        self.assertIn(f"Assets created: {len(self.plan.rows)}", output)
        self.assertNotIn(self.plan.rows[0].name, output)
        self.assertNotIn(self.plan.rows[0].review_note, output)
        self.assertNotIn("CHG-1", output)
        self.assertNotIn("BACKUP-1", output)
        self.assertEqual(self.counts(), before)

    def test_blocked_tampered_or_blank_evidence_never_calls_apply(self):
        def must_not_apply(**_kwargs):
            raise AssertionError("apply service must not be called")

        blocked = assemble_controlled_asset_import_plan(
            self.manifest,
            self.plan.rows,
            asset_count_before=self.plan.asset_count_before,
            snapshot_count_before=self.plan.snapshot_count_before,
            conflicts=(ControlledAssetImportConflict("blocked", "blocked"),),
        )
        self.plan_path.write_bytes(serialize_controlled_asset_import_plan(blocked))
        with patch.object(
            command_module,
            "apply_controlled_asset_import",
            must_not_apply,
        ), self.assertRaises(CommandError):
            self.call()

        self.plan_path.write_bytes(serialize_controlled_asset_import_plan(self.plan))
        value = json.loads(self.plan_path.read_bytes())
        value["rows"][0]["name"] = "Tampered"
        self.plan_path.write_text(json.dumps(value), encoding="utf-8")
        with patch.object(
            command_module,
            "apply_controlled_asset_import",
            must_not_apply,
        ), self.assertRaises(CommandError):
            self.call()

        self.plan_path.write_bytes(serialize_controlled_asset_import_plan(self.plan))
        for option in (
            "authorization_reference",
            "backup_reference",
            "software_revision",
        ):
            with self.subTest(option=option), patch.object(
                command_module,
                "apply_controlled_asset_import",
                must_not_apply,
            ), self.assertRaises(CommandError):
                self.call(**{option: "  "})

    def test_missing_nonregular_input_and_service_error_are_normalized(self):
        missing = self.directory / "missing.xlsx"
        with self.assertRaises(CommandError):
            call_command(
                "apply_reviewed_asset_import",
                str(missing),
                str(self.reviewed),
                str(self.manifest_path),
                str(self.plan_path),
                confirm_plan_digest=self.plan.canonical_plan_digest,
                confirm_artifact_tag=self.plan.artifact_authentication_tag,
                authorization_reference="CHG-1",
                backup_reference="BACKUP-1",
                software_revision="revision-1",
            )

        directory_input = self.directory / "directory-input"
        directory_input.mkdir()
        with self.assertRaises(CommandError):
            call_command(
                "apply_reviewed_asset_import",
                str(self.pristine),
                str(self.reviewed),
                str(directory_input),
                str(self.plan_path),
                confirm_plan_digest=self.plan.canonical_plan_digest,
                confirm_artifact_tag=self.plan.artifact_authentication_tag,
                authorization_reference="CHG-1",
                backup_reference="BACKUP-1",
                software_revision="revision-1",
            )

        with patch.object(
            command_module,
            "apply_controlled_asset_import",
            side_effect=ControlledAssetImportError(
                "database_vendor", "safe bounded message"
            ),
        ), self.assertRaisesRegex(CommandError, "database_vendor") as caught:
            self.call()
        message = str(caught.exception)
        self.assertIn("safe bounded message", message)
        self.assertNotIn(self.plan.rows[0].name, message)
        self.assertNotIn("CHG-1", message)
        self.assertNotIn("BACKUP-1", message)

    def test_errors_do_not_disclose_paths_or_database_details(self):
        missing = self.directory / "SECRET-missing.xlsx"
        with self.assertRaises(CommandError) as caught:
            call_command(
                "apply_reviewed_asset_import",
                str(missing),
                str(self.reviewed),
                str(self.manifest_path),
                str(self.plan_path),
                confirm_plan_digest=self.plan.canonical_plan_digest,
                confirm_artifact_tag=self.plan.artifact_authentication_tag,
                authorization_reference="CHG-1",
                backup_reference="BACKUP-1",
                software_revision="revision-1",
            )
        self.assertNotIn("SECRET", str(caught.exception))
        self.assertNotIn(str(self.directory), str(caught.exception))

        with patch.object(
            command_module,
            "apply_controlled_asset_import",
            side_effect=DatabaseError("SECRET database detail"),
        ), self.assertRaises(CommandError) as caught:
            self.call()
        self.assertNotIn("SECRET", str(caught.exception))
