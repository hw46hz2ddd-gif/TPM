import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connections, transaction
from django.db.migrations.recorder import MigrationRecorder

from apps.assets.models import Asset, AssetApprovalImportRun, AssetApprovalSnapshot
from apps.assets.services.controlled_asset_import_plan import (
    ControlledAssetImportManifest,
    ControlledAssetImportPlan,
    assemble_controlled_asset_import_plan,
    build_controlled_asset_import_payload,
    plan_controlled_asset_import,
    serialize_controlled_asset_import_plan,
)
from apps.assets.services.reviewed_asset_preflight import ReviewedAssetPreflight


_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")
_REQUIRED_MIGRATION = ("assets", "0004_controlled_asset_import")


class ControlledAssetImportError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _fail(code: str, message: str):
    raise ControlledAssetImportError(code, message)


def _connection_vendor(using: str) -> str:
    return connections[using].vendor


def _required_migration_is_applied(using: str) -> bool:
    connection = connections[using]
    return MigrationRecorder(connection).migration_qs.filter(
        app=_REQUIRED_MIGRATION[0],
        name=_REQUIRED_MIGRATION[1],
    ).exists()


def _current_database_name(using: str) -> str:
    with connections[using].cursor() as cursor:
        cursor.execute("SELECT current_database()")
        return cursor.fetchone()[0]


def _prepare_objects(plan: ControlledAssetImportPlan):
    assets = []
    snapshots = []
    for row in plan.rows:
        asset = Asset(
            id=row.asset_id,
            asset_code=row.asset_code,
            asset_code_key=row.asset_code_key,
            name=row.name,
            model=row.model,
            location=row.location,
            commissioning_year=row.commissioning_year,
            owner_name=row.owner_name,
            production_line=row.production_line,
            process=row.process,
            manufacturer=row.manufacturer,
            parent_id=row.parent_id,
            serial_number=row.serial_number,
            criticality=row.criticality,
            commissioning_value=row.commissioning_value,
            description=row.description,
            model_mark=row.model_mark,
        )
        snapshot = AssetApprovalSnapshot(
            asset_id=row.asset_id,
            schema_version=row.snapshot_schema_version,
            pristine_sha256=row.pristine_sha256,
            reviewed_sha256=row.reviewed_sha256,
            review_row_number=row.review_row_number,
            source_row_numbers=list(row.source_row_numbers),
            was_duplicate=row.was_duplicate,
            approved_values=row.approved_values,
            review_note=row.review_note,
        )
        assets.append(asset)
        snapshots.append(snapshot)
    return assets, snapshots


def _bulk_create_assets(assets, *, using: str, batch_size: int) -> None:
    Asset.objects.using(using).bulk_create(assets, batch_size=batch_size)


def _create_import_run(
    plan: ControlledAssetImportPlan,
    *,
    authorization_reference: str,
    backup_reference: str,
    software_revision: str,
    asset_count_after: int,
    snapshot_count_after: int,
    using: str,
) -> AssetApprovalImportRun:
    criticality_counts = dict(plan.manifest.criticality_counts)
    return AssetApprovalImportRun.objects.using(using).create(
        schema_version=1,
        plan_digest=plan.canonical_plan_digest,
        pristine_sha256=plan.manifest.pristine_sha256,
        reviewed_sha256=plan.manifest.reviewed_sha256,
        approval_schema_version=1,
        authorization_reference=authorization_reference.strip(),
        backup_reference=backup_reference.strip(),
        software_revision=software_revision.strip(),
        environment_id=plan.manifest.environment_id,
        database_name=plan.manifest.database_name,
        asset_count_before=plan.asset_count_before,
        asset_count_after=asset_count_after,
        snapshot_count_before=plan.snapshot_count_before,
        snapshot_count_after=snapshot_count_after,
        created_asset_count=len(plan.rows),
        created_snapshot_count=len(plan.rows),
        approval_count=plan.manifest.approval_count,
        duplicate_group_count=plan.manifest.duplicate_group_count,
        criticality_a_count=criticality_counts["A"],
        criticality_b_count=criticality_counts["B"],
        criticality_c_count=criticality_counts["C"],
        blank_parent_count=plan.manifest.blank_parent_count,
        blank_serial_count=plan.manifest.blank_serial_count,
        ordered_asset_id_digest=plan.ordered_asset_id_digest,
    )


def _bulk_create_snapshots(snapshots, *, using: str, batch_size: int) -> None:
    AssetApprovalSnapshot.objects.using(using).bulk_create(
        snapshots,
        batch_size=batch_size,
    )


def _verify_imported_state(
    plan: ControlledAssetImportPlan,
    run: AssetApprovalImportRun,
    *,
    using: str,
) -> None:
    asset_manager = Asset.objects.using(using)
    snapshot_manager = AssetApprovalSnapshot.objects.using(using)
    if asset_manager.count() != run.asset_count_after:
        _fail("verification_failed", "资产全局计数与导入运行记录不一致。")
    if snapshot_manager.count() != run.snapshot_count_after:
        _fail("verification_failed", "批准快照全局计数与导入运行记录不一致。")

    planned_pairs = {(row.asset_id, row.asset_code_key) for row in plan.rows}
    stored_pairs = set(
        asset_manager.filter(pk__in=[row.asset_id for row in plan.rows]).values_list(
            "pk", "asset_code_key"
        )
    )
    if stored_pairs != planned_pairs:
        _fail("verification_failed", "导入资产精确集合核验失败。")

    expected_snapshots = {
        row.asset_id: (row.pristine_sha256, row.reviewed_sha256) for row in plan.rows
    }
    stored_snapshots = {
        asset_id: (pristine, reviewed)
        for asset_id, pristine, reviewed in snapshot_manager.filter(
            asset_id__in=expected_snapshots,
            import_run=run,
        ).values_list("asset_id", "pristine_sha256", "reviewed_sha256")
    }
    if stored_snapshots != expected_snapshots:
        _fail("verification_failed", "批准快照精确集合核验失败。")


def _lock_import_tables(using: str) -> None:
    connection = connections[using]
    table_names = (
        AssetApprovalImportRun._meta.db_table,
        AssetApprovalSnapshot._meta.db_table,
        Asset._meta.db_table,
    )
    quoted = ", ".join(connection.ops.quote_name(name) for name in table_names)
    with connection.cursor() as cursor:
        cursor.execute(f"LOCK TABLE {quoted} IN SHARE ROW EXCLUSIVE MODE")


def _raise_live_conflict(plan: ControlledAssetImportPlan) -> None:
    priorities = (
        "prior_plan",
        "prior_hash_pair",
        "asset_id_overlap",
        "asset_uuid_overlap",
        "prior_snapshot",
    )
    priority = {code: index for index, code in enumerate(priorities)}
    conflicts = sorted(
        enumerate(plan.conflicts),
        key=lambda item: (priority.get(item[1].code, len(priorities)), item[0]),
    )
    if conflicts:
        ordered = [conflict for _index, conflict in conflicts]
        message = "；".join(
            f"{conflict.code}: {conflict.message}" for conflict in ordered
        )
        _fail(ordered[0].code, message)


def apply_controlled_asset_import(
    *,
    preflight: ReviewedAssetPreflight,
    manifest: ControlledAssetImportManifest,
    supplied_plan: ControlledAssetImportPlan,
    confirmed_plan_digest: str,
    confirmed_artifact_authentication_tag: str,
    authorization_reference: str,
    backup_reference: str,
    software_revision: str,
    using: str = "default",
) -> AssetApprovalImportRun:
    if settings.DEBUG:
        _fail("debug_enabled", "受控资产导入不能在 DEBUG 模式执行。")

    references = {
        "authorization_reference": authorization_reference,
        "backup_reference": backup_reference,
        "software_revision": software_revision,
    }
    for value in references.values():
        if not isinstance(value, str) or not value.strip():
            _fail("reference_missing", "执行授权、备份和软件版本引用均不能为空。")

    if (
        not isinstance(confirmed_plan_digest, str)
        or _SHA256_PATTERN.fullmatch(confirmed_plan_digest) is None
    ):
        _fail("digest_invalid", "确认摘要必须是 64 位小写十六进制 SHA-256。")
    if confirmed_plan_digest != supplied_plan.canonical_plan_digest:
        _fail("digest_mismatch", "确认摘要与计划摘要不一致。")
    if (
        not isinstance(confirmed_artifact_authentication_tag, str)
        or _SHA256_PATTERN.fullmatch(confirmed_artifact_authentication_tag) is None
    ):
        _fail("artifact_tag_invalid", "确认工件认证标签格式无效。")
    if (
        confirmed_artifact_authentication_tag
        != supplied_plan.artifact_authentication_tag
    ):
        _fail("artifact_tag_mismatch", "确认工件认证标签与计划不一致。")
    if not supplied_plan.executable or supplied_plan.conflicts:
        _fail("plan_blocked", "阻塞计划不可执行。")
    try:
        serialize_controlled_asset_import_plan(supplied_plan)
        rebuilt_rows = build_controlled_asset_import_payload(preflight, manifest)
        rebuilt = assemble_controlled_asset_import_plan(
            manifest,
            rebuilt_rows,
            asset_count_before=supplied_plan.asset_count_before,
            snapshot_count_before=supplied_plan.snapshot_count_before,
        )
    except ValidationError as exc:
        raise ControlledAssetImportError(
            "plan_changed", "工作簿、清单或计划内容不再匹配。"
        ) from exc
    if rebuilt.canonical_plan_digest != supplied_plan.canonical_plan_digest:
        _fail("plan_changed", "工作簿、清单或计划内容不再匹配。")

    if getattr(settings, "TPM_ENVIRONMENT_ID", "") != manifest.environment_id:
        _fail("environment_mismatch", "部署环境标识与执行清单不一致。")
    if _connection_vendor(using) != "postgresql":
        _fail("database_vendor", "受控资产导入只能在 PostgreSQL 执行。")
    if not _required_migration_is_applied(using):
        _fail("migration_missing", "受控资产导入迁移尚未应用。")
    if _current_database_name(using) != manifest.database_name:
        _fail("database_name_mismatch", "当前 PostgreSQL 数据库与执行清单不一致。")

    connection = connections[using]
    if connection.in_atomic_block or not connection.get_autocommit():
        _fail(
            "transaction_nested",
            "受控资产导入必须拥有最外层持久事务。",
        )

    assets, snapshots = _prepare_objects(rebuilt)
    batch_size = 100
    try:
        with transaction.atomic(using=using, durable=True):
            _lock_import_tables(using)
            live_plan = plan_controlled_asset_import(preflight, manifest, using=using)
            if live_plan.canonical_plan_digest != supplied_plan.canonical_plan_digest:
                _fail("plan_changed", "事务内重算计划摘要不一致。")
            if not live_plan.executable:
                _raise_live_conflict(live_plan)

            _bulk_create_assets(assets, using=using, batch_size=batch_size)
            asset_count_after = Asset.objects.using(using).count()
            snapshot_count_after = live_plan.snapshot_count_before + len(snapshots)
            run = _create_import_run(
                live_plan,
                authorization_reference=authorization_reference,
                backup_reference=backup_reference,
                software_revision=software_revision,
                asset_count_after=asset_count_after,
                snapshot_count_after=snapshot_count_after,
                using=using,
            )
            for snapshot in snapshots:
                snapshot.import_run_id = run.pk
            _bulk_create_snapshots(snapshots, using=using, batch_size=batch_size)
            _verify_imported_state(live_plan, run, using=using)
    except IntegrityError as exc:
        raise ControlledAssetImportError(
            "integrity_conflict", "数据库完整性约束阻止了受控资产导入。"
        ) from exc
    return run
