import hashlib
from uuid import UUID

from apps.assets.models import AssetApprovalImportRun, AssetApprovalSnapshot
from apps.assets.services.controlled_asset_import_plan import canonical_json_bytes


class ControlledAssetImportReceiptError(Exception):
    pass


def _fail(message: str):
    raise ControlledAssetImportReceiptError(message)


def build_controlled_asset_import_receipt(
    run_id: UUID,
    *,
    using: str = "default",
) -> bytes:
    run = AssetApprovalImportRun.objects.using(using).filter(pk=run_id).first()
    if run is None:
        _fail("Controlled asset import run does not exist.")

    if run.asset_count_after != run.asset_count_before + run.created_asset_count:
        _fail("Asset count evidence is inconsistent.")
    if run.snapshot_count_after != run.snapshot_count_before + run.created_snapshot_count:
        _fail("Snapshot count evidence is inconsistent.")
    if run.created_asset_count != run.approval_count:
        _fail("Created asset count does not match approval count.")
    if run.created_snapshot_count != run.approval_count:
        _fail("Created snapshot count does not match approval count.")
    if (
        run.criticality_a_count
        + run.criticality_b_count
        + run.criticality_c_count
        != run.approval_count
    ):
        _fail("Criticality control counts are inconsistent.")

    snapshots = list(
        AssetApprovalSnapshot.objects.using(using)
        .filter(import_run=run)
        .order_by("asset__asset_code_key")
        .values_list(
            "asset__asset_code_key",
            "pristine_sha256",
            "reviewed_sha256",
        )
    )
    if len(snapshots) != run.created_snapshot_count:
        _fail("Linked snapshot count is inconsistent.")
    if any(
        pristine != run.pristine_sha256 or reviewed != run.reviewed_sha256
        for _asset_key, pristine, reviewed in snapshots
    ):
        _fail("Linked snapshot workbook hashes are inconsistent.")
    ordered_digest = hashlib.sha256(
        canonical_json_bytes([asset_key for asset_key, _pristine, _reviewed in snapshots])
    ).hexdigest()
    if ordered_digest != run.ordered_asset_id_digest:
        _fail("Linked snapshot asset digest is inconsistent.")

    return canonical_json_bytes(
        {
            "schema_version": 1,
            "run_id": str(run.pk),
            "recorded_at": run.created_at.isoformat(),
            "plan_digest": run.plan_digest,
            "pristine_sha256": run.pristine_sha256,
            "reviewed_sha256": run.reviewed_sha256,
            "approval_schema_version": run.approval_schema_version,
            "authorization_reference": run.authorization_reference,
            "backup_reference": run.backup_reference,
            "software_revision": run.software_revision,
            "environment_id": run.environment_id,
            "database_name": run.database_name,
            "counts": {
                "asset_before": run.asset_count_before,
                "asset_after": run.asset_count_after,
                "snapshot_before": run.snapshot_count_before,
                "snapshot_after": run.snapshot_count_after,
                "created_assets": run.created_asset_count,
                "created_snapshots": run.created_snapshot_count,
            },
            "controls": {
                "approval_count": run.approval_count,
                "duplicate_group_count": run.duplicate_group_count,
                "criticality": {
                    "A": run.criticality_a_count,
                    "B": run.criticality_b_count,
                    "C": run.criticality_c_count,
                },
                "blank_parent_count": run.blank_parent_count,
                "blank_serial_count": run.blank_serial_count,
            },
            "ordered_asset_id_digest": run.ordered_asset_id_digest,
            "linked_snapshot_count": len(snapshots),
        }
    )
