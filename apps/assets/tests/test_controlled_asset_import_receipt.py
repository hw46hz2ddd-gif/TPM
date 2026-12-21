import json
from uuid import UUID, uuid4

from django.db import connection
from django.test import TestCase

from apps.assets.models import Asset, AssetApprovalImportRun, AssetApprovalSnapshot
from apps.assets.services.controlled_asset_import_plan import (
    assemble_controlled_asset_import_plan,
    build_controlled_asset_import_payload,
)
from apps.assets.services.controlled_asset_import_receipt import (
    ControlledAssetImportReceiptError,
    build_controlled_asset_import_receipt,
)
from apps.assets.tests.test_controlled_asset_import_plan import (
    approval,
    create_import_run,
    manifest_for,
    preflight,
)


def create_receipt_fixture(*, asset_id: UUID | None = None):
    result = preflight(approval("Receipt-Pump", review_note="Sensitive review note"))
    manifest = manifest_for(result)
    plan = assemble_controlled_asset_import_plan(
        manifest,
        build_controlled_asset_import_payload(result, manifest),
        asset_count_before=0,
        snapshot_count_before=0,
    )
    run = create_import_run(plan)
    row = plan.rows[0]
    asset = Asset.objects.create(
        id=row.asset_id if asset_id is None else asset_id,
        asset_code=row.asset_code,
        name=row.name,
        model=row.model,
        location=row.location,
        commissioning_year=row.commissioning_year,
        owner_name=row.owner_name,
        production_line=row.production_line,
        process=row.process,
        manufacturer=row.manufacturer,
        serial_number=row.serial_number,
        criticality=row.criticality,
        commissioning_value=row.commissioning_value,
        description=row.description,
        model_mark=row.model_mark,
    )
    AssetApprovalSnapshot.objects.create(
        asset=asset,
        import_run=run,
        schema_version=row.snapshot_schema_version,
        pristine_sha256=row.pristine_sha256,
        reviewed_sha256=row.reviewed_sha256,
        review_row_number=row.review_row_number,
        source_row_numbers=list(row.source_row_numbers),
        was_duplicate=row.was_duplicate,
        approved_values=row.approved_values,
        review_note=row.review_note,
    )
    return run, asset, plan


class ControlledAssetImportReceiptTests(TestCase):
    def test_receipt_rejects_a_snapshot_linked_to_another_approved_identity_uuid(self):
        # UUIDv5 for "other-pump" under import schema v1 and the same reviewed hash.
        # The code, snapshot evidence, ordered digest and counts stay unchanged.
        run, asset, plan = create_receipt_fixture(
            asset_id=UUID("ab6d1252-3d64-5a7b-86b8-033383de74dd")
        )
        self.assertNotEqual(asset.pk, plan.rows[0].asset_id)
        with self.assertRaisesRegex(ControlledAssetImportReceiptError, "UUID"):
            build_controlled_asset_import_receipt(run.pk)

    def test_receipt_is_canonical_complete_metadata_without_asset_values(self):
        run, asset, plan = create_receipt_fixture()
        # Pin the v1 identity of "receipt-pump" independently of the planner.
        self.assertEqual(asset.pk, UUID("aabebdaf-a2d3-5a04-8750-9459c8f0981d"))
        before = (
            Asset.objects.count(),
            AssetApprovalSnapshot.objects.count(),
            AssetApprovalImportRun.objects.count(),
        )

        first = build_controlled_asset_import_receipt(run.pk)
        second = build_controlled_asset_import_receipt(run.pk)

        self.assertEqual(first, second)
        value = json.loads(first)
        self.assertEqual(
            set(value),
            {
                "schema_version",
                "run_id",
                "recorded_at",
                "plan_digest",
                "pristine_sha256",
                "reviewed_sha256",
                "approval_schema_version",
                "authorization_reference",
                "backup_reference",
                "software_revision",
                "environment_id",
                "database_name",
                "counts",
                "controls",
                "ordered_asset_id_digest",
                "linked_snapshot_count",
            },
        )
        self.assertEqual(value["schema_version"], 1)
        self.assertEqual(value["run_id"], str(run.pk))
        self.assertEqual(value["recorded_at"], run.created_at.isoformat())
        self.assertEqual(value["plan_digest"], plan.canonical_plan_digest)
        self.assertEqual(value["pristine_sha256"], plan.manifest.pristine_sha256)
        self.assertEqual(value["reviewed_sha256"], plan.manifest.reviewed_sha256)
        self.assertEqual(value["environment_id"], plan.manifest.environment_id)
        self.assertEqual(value["database_name"], plan.manifest.database_name)
        self.assertEqual(
            value["counts"],
            {
                "asset_before": 0,
                "asset_after": 1,
                "snapshot_before": 0,
                "snapshot_after": 1,
                "created_assets": 1,
                "created_snapshots": 1,
            },
        )
        self.assertEqual(value["controls"]["approval_count"], 1)
        self.assertEqual(value["controls"]["criticality"], {"A": 1, "B": 0, "C": 0})
        self.assertEqual(value["linked_snapshot_count"], 1)
        self.assertEqual(value["ordered_asset_id_digest"], plan.ordered_asset_id_digest)
        rendered = first.decode("utf-8")
        self.assertNotIn(asset.name, rendered)
        self.assertNotIn("Sensitive review note", rendered)
        self.assertNotIn("approved_values", rendered)
        self.assertEqual(
            (
                Asset.objects.count(),
                AssetApprovalSnapshot.objects.count(),
                AssetApprovalImportRun.objects.count(),
            ),
            before,
        )

    def test_unknown_or_inconsistent_run_is_rejected(self):
        with self.assertRaises(ControlledAssetImportReceiptError):
            build_controlled_asset_import_receipt(uuid4())

        run, _asset, _plan = create_receipt_fixture()
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE assets_assetapprovalsnapshot SET reviewed_sha256 = %s "
                "WHERE import_run_id = %s",
                ["f" * 64, str(run.pk).replace("-", "") if connection.vendor == "sqlite" else run.pk],
            )
        with self.assertRaises(ControlledAssetImportReceiptError):
            build_controlled_asset_import_receipt(run.pk)

    def test_receipt_uses_immutable_parent_first_evidence_after_code_change(self):
        result = preflight(
            approval("A-Child", parent_asset_code="z-parent", row_number=3),
            approval("Z-Parent"),
        )
        manifest = manifest_for(result)
        plan = assemble_controlled_asset_import_plan(
            manifest,
            build_controlled_asset_import_payload(result, manifest),
            asset_count_before=0,
            snapshot_count_before=0,
        )
        run = create_import_run(plan)
        assets = {}
        for row in plan.rows:
            asset = Asset.objects.create(
                id=row.asset_id,
                asset_code=row.asset_code,
                name=row.name,
                model=row.model,
                location=row.location,
                commissioning_year=row.commissioning_year,
                owner_name=row.owner_name,
                parent_id=row.parent_id,
            )
            assets[row.asset_code_key] = asset
            AssetApprovalSnapshot.objects.create(
                asset=asset,
                import_run=run,
                schema_version=row.snapshot_schema_version,
                pristine_sha256=row.pristine_sha256,
                reviewed_sha256=row.reviewed_sha256,
                review_row_number=row.review_row_number,
                source_row_numbers=list(row.source_row_numbers),
                was_duplicate=row.was_duplicate,
                approved_values=row.approved_values,
                review_note=row.review_note,
            )
        child = assets["a-child"]
        child.asset_code = "Changed-Operational-Code"
        child.save(update_fields={"asset_code"})

        receipt = json.loads(build_controlled_asset_import_receipt(run.pk))

        self.assertEqual(receipt["ordered_asset_id_digest"], plan.ordered_asset_id_digest)
