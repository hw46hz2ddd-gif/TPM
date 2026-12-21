import hashlib
from uuid import UUID

from django.core.exceptions import ValidationError

from apps.assets.models import (
    AssetApprovalImportRun,
    AssetApprovalSnapshot,
    normalize_asset_code,
)
from apps.assets.services.asset_approval_evidence import (
    approved_literal_text,
    validate_approved_values,
)
from apps.assets.services.controlled_asset_import_plan import (
    canonical_json_bytes,
    controlled_asset_uuid,
)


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
        .values_list(
            "asset_id",
            "approved_values",
            "pristine_sha256",
            "reviewed_sha256",
        )
    )
    if len(snapshots) != run.created_snapshot_count:
        _fail("Linked snapshot count is inconsistent.")
    if any(
        pristine != run.pristine_sha256 or reviewed != run.reviewed_sha256
        for _asset_id, _approved_values, pristine, reviewed in snapshots
    ):
        _fail("Linked snapshot workbook hashes are inconsistent.")

    parents = {}
    for asset_id, approved_values, _pristine, _reviewed in snapshots:
        try:
            validate_approved_values(approved_values)
            asset_key = normalize_asset_code(
                approved_literal_text(approved_values["values"][0])
            )
            parent_key = normalize_asset_code(
                approved_literal_text(approved_values["values"][1])
            )
        except (KeyError, TypeError, ValidationError) as exc:
            raise ControlledAssetImportReceiptError(
                "Linked snapshot evidence is inconsistent."
            ) from exc
        if not asset_key or asset_key in parents:
            _fail("Linked snapshot asset identities are inconsistent.")
        if asset_id != controlled_asset_uuid(run.reviewed_sha256, asset_key):
            _fail("Linked snapshot asset UUID does not match its approved identity.")
        parents[asset_key] = parent_key or None
    if any(parent is not None and parent not in parents for parent in parents.values()):
        _fail("Linked snapshot parent evidence is inconsistent.")

    ordered_keys = []
    state = {}

    def visit(asset_key: str) -> None:
        if state.get(asset_key) == 1:
            _fail("Linked snapshot parent evidence is inconsistent.")
        if state.get(asset_key) == 2:
            return
        state[asset_key] = 1
        parent_key = parents[asset_key]
        if parent_key is not None:
            visit(parent_key)
        state[asset_key] = 2
        ordered_keys.append(asset_key)

    for asset_key in sorted(parents):
        visit(asset_key)
    ordered_digest = hashlib.sha256(
        canonical_json_bytes(ordered_keys)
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
