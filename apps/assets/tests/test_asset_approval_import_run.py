import os
import uuid
from unittest import skipUnless

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import PROTECT
from django.db.models.fields import NOT_PROVIDED
from django.db.models.functions import Now
from django.test import SimpleTestCase, TestCase, TransactionTestCase

from apps.assets.models import Asset, AssetApprovalImportRun, AssetApprovalSnapshot
from apps.assets.services.asset_approval_evidence import (
    APPROVAL_HEADERS_V1,
    serialize_approved_values,
)


def valid_run_values(**overrides):
    values = {
        "schema_version": 1,
        "plan_digest": "a" * 64,
        "pristine_sha256": "b" * 64,
        "reviewed_sha256": "c" * 64,
        "approval_schema_version": 1,
        "authorization_reference": "CHG-2026-001",
        "backup_reference": "BACKUP-2026-001",
        "software_revision": "0123456789abcdef",
        "environment_id": "factory-production",
        "database_name": "tpm",
        "asset_count_before": 3,
        "asset_count_after": 5,
        "snapshot_count_before": 1,
        "snapshot_count_after": 3,
        "created_asset_count": 2,
        "created_snapshot_count": 2,
        "approval_count": 2,
        "duplicate_group_count": 1,
        "criticality_a_count": 1,
        "criticality_b_count": 1,
        "criticality_c_count": 0,
        "blank_parent_count": 2,
        "blank_serial_count": 1,
        "ordered_asset_id_digest": "d" * 64,
    }
    values.update(overrides)
    return values


class ControlledImportSettingsTests(SimpleTestCase):
    def test_environment_identifier_is_trimmed_and_defaults_to_blank(self):
        self.assertEqual(
            settings.TPM_ENVIRONMENT_ID,
            os.environ.get("TPM_ENVIRONMENT_ID", "").strip(),
        )


class AssetApprovalImportRunShapeTests(TestCase):
    def test_run_records_complete_immutable_success_metadata(self):
        run = AssetApprovalImportRun.objects.create(**valid_run_values())

        self.assertIsInstance(run.pk, uuid.UUID)
        self.assertEqual(run.schema_version, 1)
        self.assertEqual(run.approval_schema_version, 1)
        self.assertEqual(run.created_asset_count, 2)
        self.assertEqual(run.created_snapshot_count, 2)
        self.assertEqual(run.asset_count_after, 5)
        self.assertEqual(run.snapshot_count_after, 3)
        self.assertIsNotNone(run.created_at)

        created_at = AssetApprovalImportRun._meta.get_field("created_at")
        self.assertIsNot(created_at.db_default, NOT_PROVIDED)
        self.assertIsInstance(created_at.db_default, Now)
        self.assertFalse(created_at.editable)

    def test_run_digest_uniqueness_and_snapshot_relation_shape(self):
        plan_field = AssetApprovalImportRun._meta.get_field("plan_digest")
        snapshot_field = AssetApprovalSnapshot._meta.get_field("import_run")

        self.assertTrue(plan_field.unique)
        self.assertEqual(plan_field.max_length, 64)
        self.assertTrue(snapshot_field.null)
        self.assertTrue(snapshot_field.blank)
        self.assertIs(snapshot_field.remote_field.on_delete, PROTECT)
        self.assertEqual(snapshot_field.remote_field.related_name, "approval_snapshots")

        constraints = {
            constraint.name for constraint in AssetApprovalImportRun._meta.constraints
        }
        self.assertIn("assets_import_run_hash_pair_unique", constraints)
        self.assertIn("assets_import_run_asset_counts_match", constraints)
        self.assertIn("assets_import_run_snapshot_counts_match", constraints)
        self.assertIn("assets_import_run_created_counts_match", constraints)
        self.assertIn("assets_import_run_criticality_counts_match", constraints)

    def test_run_rejects_invalid_hashes_blank_references_and_inconsistent_counts(self):
        cases = (
            {"plan_digest": "A" * 64},
            {"pristine_sha256": "b" * 63},
            {"reviewed_sha256": "z" * 64},
            {"ordered_asset_id_digest": ""},
            {"authorization_reference": "  "},
            {"backup_reference": ""},
            {"software_revision": ""},
            {"environment_id": ""},
            {"database_name": ""},
            {"asset_count_after": 6},
            {"snapshot_count_after": 4},
            {"created_asset_count": 1},
            {"created_snapshot_count": 1},
            {"criticality_c_count": 1},
        )

        for overrides in cases:
            with self.subTest(overrides=overrides):
                with self.assertRaises(ValidationError):
                    AssetApprovalImportRun(**valid_run_values(**overrides)).full_clean()

    def test_run_trims_required_references_without_interpreting_them(self):
        run = AssetApprovalImportRun.objects.create(
            **valid_run_values(
                authorization_reference="  CHANGE / external  ",
                backup_reference="  opaque backup  ",
                software_revision="  deploy-123  ",
                environment_id="  factory-production  ",
                database_name="  tpm  ",
            )
        )

        self.assertEqual(run.authorization_reference, "CHANGE / external")
        self.assertEqual(run.backup_reference, "opaque backup")
        self.assertEqual(run.software_revision, "deploy-123")
        self.assertEqual(run.environment_id, "factory-production")
        self.assertEqual(run.database_name, "tpm")


class AssetApprovalImportRunImmutabilityTests(TransactionTestCase):
    def create_run(self, **overrides):
        return AssetApprovalImportRun.objects.create(**valid_run_values(**overrides))

    def test_instance_and_queryset_mutations_are_rejected(self):
        run = self.create_run()
        run.authorization_reference = "changed"

        with self.assertRaises(ValidationError):
            run.save()
        with self.assertRaises(ValidationError):
            run.delete()
        with self.assertRaises(ValidationError):
            AssetApprovalImportRun.objects.filter(pk=run.pk).update(
                authorization_reference="changed"
            )
        with self.assertRaises(ValidationError):
            AssetApprovalImportRun.objects.filter(pk=run.pk).delete()
        with self.assertRaises(ValidationError):
            AssetApprovalImportRun.objects.bulk_update(
                [run], ["authorization_reference"]
            )
        with self.assertRaises(ValidationError):
            AssetApprovalImportRun.objects.bulk_create(
                [AssetApprovalImportRun(**valid_run_values(plan_digest="e" * 64))]
            )
        with self.assertRaises(ValidationError):
            AssetApprovalImportRun.objects.update_or_create(
                plan_digest=run.plan_digest,
                defaults={"authorization_reference": "changed"},
            )

        run.refresh_from_db()
        self.assertEqual(run.authorization_reference, "CHG-2026-001")

    def test_snapshot_relation_is_linked_and_run_remains_protected(self):
        run = self.create_run()
        asset = Asset.objects.create(
            asset_code="Run-Linked-Pump",
            name="Run linked pump",
            model="RLP-1",
            location="Room 1",
            commissioning_year=2024,
            owner_name="Li Wei",
        )
        values = [None] * len(APPROVAL_HEADERS_V1)
        values[0] = asset.asset_code
        snapshot = AssetApprovalSnapshot.objects.create(
            asset=asset,
            import_run=run,
            schema_version=1,
            pristine_sha256=run.pristine_sha256,
            reviewed_sha256=run.reviewed_sha256,
            review_row_number=2,
            source_row_numbers=[2],
            was_duplicate=False,
            approved_values=serialize_approved_values(tuple(values)),
            review_note="",
        )

        self.assertEqual(snapshot.import_run_id, run.pk)
        self.assertEqual(
            list(run.approval_snapshots.values_list("pk", flat=True)),
            [asset.pk],
        )
        with self.assertRaises(ValidationError):
            run.delete()

    def test_database_constraints_reject_invalid_counts_and_duplicate_hash_pair(self):
        self.create_run()

        invalid_counts = AssetApprovalImportRun(
            **valid_run_values(
                plan_digest="e" * 64,
                pristine_sha256="f" * 64,
                reviewed_sha256="0" * 64,
                asset_count_after=6,
            )
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                invalid_counts.save_base(raw=True, force_insert=True)

        duplicate_pair = AssetApprovalImportRun(
            **valid_run_values(plan_digest="f" * 64)
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                duplicate_pair.save_base(raw=True, force_insert=True)

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL constraint identity")
    def test_raw_inserts_hit_the_named_constraints_not_a_missing_timestamp(self):
        invalid_counts = AssetApprovalImportRun(
            **valid_run_values(asset_count_after=6)
        )
        with self.assertRaises(IntegrityError) as caught:
            with transaction.atomic():
                invalid_counts.save_base(raw=True, force_insert=True)
        self.assertEqual(
            caught.exception.__cause__.diag.constraint_name,
            "assets_import_run_asset_counts_match",
        )
