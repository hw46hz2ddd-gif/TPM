import re
import uuid

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models.functions import Now

from apps.assets.services.asset_approval_evidence import (
    APPROVAL_SCHEMA_VERSION,
    approved_literal_text,
    validate_approved_values,
)


def normalize_asset_code(value: str) -> str:
    """Return the case-insensitive comparison key for an asset code."""
    return value.strip().casefold()


class Asset(models.Model):
    class Criticality(models.TextChoices):
        UNRECORDED = "", "未记录"
        A = "A", "A"
        B = "B", "B"
        C = "C", "C"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    asset_code = models.CharField(max_length=255)
    asset_code_key = models.TextField(unique=True, editable=False)
    name = models.CharField(max_length=255)
    model = models.CharField(max_length=255)
    location = models.CharField(max_length=255)
    commissioning_year = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    owner_name = models.CharField(max_length=255)
    production_line = models.CharField(max_length=255, blank=True)
    process = models.CharField(max_length=255, blank=True)
    manufacturer = models.CharField(max_length=255, blank=True)
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
    )
    serial_number = models.CharField(max_length=255, blank=True, default="")
    criticality = models.CharField(
        max_length=1,
        choices=Criticality.choices,
        blank=True,
        default=Criticality.UNRECORDED,
    )
    commissioning_value = models.CharField(max_length=255, blank=True, default="")
    description = models.TextField(blank=True, default="")
    model_mark = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("asset_code_key",)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(commissioning_year__gt=0),
                name="assets_commissioning_year_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(criticality__in=("", "A", "B", "C")),
                name="assets_criticality_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(parent__isnull=True) | ~models.Q(parent=models.F("id")),
                name="assets_parent_not_self",
            ),
        ]

    def full_clean(self, exclude=None, validate_unique=True, validate_constraints=True):
        self._full_clean_exclude = set(exclude or ())
        try:
            return super().full_clean(
                exclude=exclude,
                validate_unique=validate_unique,
                validate_constraints=validate_constraints,
            )
        finally:
            del self._full_clean_exclude

    def clean(self):
        super().clean()
        if self.parent_id is None:
            return

        seen = {self.pk: 0}
        path_codes = [self.asset_code]
        parent_id = self.parent_id
        while parent_id is not None:
            if parent_id in seen:
                cycle_start = seen[parent_id]
                cycle_codes = path_codes[cycle_start:] + [path_codes[cycle_start]]
                message = f"父资产关系不能形成循环：{' -> '.join(cycle_codes)}。"
                if "parent" in getattr(self, "_full_clean_exclude", set()):
                    raise ValidationError(message)
                raise ValidationError({"parent": message})
            parent_row = (
                type(self).objects.filter(pk=parent_id)
                .values_list("parent_id", "asset_code")
                .first()
            )
            if parent_row is None:
                return
            seen[parent_id] = len(path_codes)
            parent_id, parent_code = parent_row
            path_codes.append(parent_code)

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            update_fields = set(update_fields)
            if "asset_code" in update_fields:
                self.asset_code = self.asset_code.strip()
                self.asset_code_key = normalize_asset_code(self.asset_code)
                update_fields.update({"asset_code_key"})
            update_fields.add("updated_at")
            kwargs["update_fields"] = update_fields
        else:
            self.asset_code = self.asset_code.strip()
            self.asset_code_key = normalize_asset_code(self.asset_code)

        super().save(*args, **kwargs)


class AssetApprovalImportRunQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("批准资产导入运行不可批量修改。")

    def delete(self):
        raise ValidationError("批准资产导入运行不可批量删除。")

    def bulk_create(self, *args, **kwargs):
        raise ValidationError("批准资产导入运行不支持批量创建。")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("批准资产导入运行不可批量修改。")

    def update_or_create(self, defaults=None, create_defaults=None, **kwargs):
        raise ValidationError("批准资产导入运行不支持 update_or_create。")


class AssetApprovalImportRunManager(
    models.Manager.from_queryset(AssetApprovalImportRunQuerySet)
):
    pass


class AssetApprovalImportRun(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    schema_version = models.PositiveSmallIntegerField(default=1)
    plan_digest = models.CharField(max_length=64, unique=True)
    pristine_sha256 = models.CharField(max_length=64)
    reviewed_sha256 = models.CharField(max_length=64)
    approval_schema_version = models.PositiveSmallIntegerField(default=1)
    authorization_reference = models.TextField()
    backup_reference = models.TextField()
    software_revision = models.TextField()
    environment_id = models.TextField()
    database_name = models.TextField()
    asset_count_before = models.PositiveIntegerField()
    asset_count_after = models.PositiveIntegerField()
    snapshot_count_before = models.PositiveIntegerField()
    snapshot_count_after = models.PositiveIntegerField()
    created_asset_count = models.PositiveIntegerField()
    created_snapshot_count = models.PositiveIntegerField()
    approval_count = models.PositiveIntegerField()
    duplicate_group_count = models.PositiveIntegerField()
    criticality_a_count = models.PositiveIntegerField()
    criticality_b_count = models.PositiveIntegerField()
    criticality_c_count = models.PositiveIntegerField()
    blank_parent_count = models.PositiveIntegerField()
    blank_serial_count = models.PositiveIntegerField()
    ordered_asset_id_digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(db_default=Now(), editable=False)
    objects = AssetApprovalImportRunManager()

    class Meta:
        base_manager_name = "objects"
        constraints = [
            models.UniqueConstraint(
                fields=("pristine_sha256", "reviewed_sha256"),
                name="assets_import_run_hash_pair_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(schema_version=1),
                name="assets_import_run_schema_v1",
            ),
            models.CheckConstraint(
                condition=models.Q(approval_schema_version=1),
                name="assets_import_run_approval_schema_v1",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(authorization_reference="")
                    & ~models.Q(backup_reference="")
                    & ~models.Q(software_revision="")
                    & ~models.Q(environment_id="")
                    & ~models.Q(database_name="")
                ),
                name="assets_import_run_references_nonblank",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    asset_count_after=models.F("asset_count_before")
                    + models.F("created_asset_count")
                ),
                name="assets_import_run_asset_counts_match",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    snapshot_count_after=models.F("snapshot_count_before")
                    + models.F("created_snapshot_count")
                ),
                name="assets_import_run_snapshot_counts_match",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(created_asset_count=models.F("approval_count"))
                    & models.Q(created_snapshot_count=models.F("approval_count"))
                ),
                name="assets_import_run_created_counts_match",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    approval_count=models.F("criticality_a_count")
                    + models.F("criticality_b_count")
                    + models.F("criticality_c_count")
                ),
                name="assets_import_run_criticality_counts_match",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        for field_name in (
            "plan_digest",
            "pristine_sha256",
            "reviewed_sha256",
            "ordered_asset_id_digest",
        ):
            value = getattr(self, field_name)
            if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
                errors[field_name] = "必须是 64 位小写十六进制 SHA-256。"

        for field_name in (
            "authorization_reference",
            "backup_reference",
            "software_revision",
            "environment_id",
            "database_name",
        ):
            value = getattr(self, field_name)
            normalized = value.strip() if isinstance(value, str) else ""
            setattr(self, field_name, normalized)
            if not normalized:
                errors[field_name] = "不能为空。"

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("批准资产导入运行创建后不可修改。")
        if kwargs.get("force_update") or kwargs.get("update_fields") is not None:
            raise ValidationError("批准资产导入运行首次保存不接受更新选项。")
        database = kwargs.get("using") or self._state.db
        if type(self).objects.using(database).filter(pk=self.pk).exists():
            raise ValidationError("批准资产导入运行已存在。")
        self.full_clean(validate_unique=False, validate_constraints=False)
        kwargs["force_insert"] = True
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("批准资产导入运行不可删除。")


class AssetApprovalSnapshotQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("批准证据快照不可批量修改。")

    def delete(self):
        raise ValidationError("批准证据快照不可批量删除。")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("批准证据快照不可批量修改。")

    def update_or_create(self, defaults=None, create_defaults=None, **kwargs):
        raise ValidationError("批准证据快照不支持 update_or_create。")

    def bulk_create(
        self,
        objs,
        batch_size=None,
        ignore_conflicts=False,
        update_conflicts=False,
        update_fields=None,
        unique_fields=None,
    ):
        if ignore_conflicts or update_conflicts:
            raise ValidationError("批准证据快照不允许冲突忽略或冲突更新。")
        # Plain bulk creation is reserved for a future fully validating import service.
        return super().bulk_create(
            objs,
            batch_size=batch_size,
            ignore_conflicts=ignore_conflicts,
            update_conflicts=update_conflicts,
            update_fields=update_fields,
            unique_fields=unique_fields,
        )


class AssetApprovalSnapshotManager(
    models.Manager.from_queryset(AssetApprovalSnapshotQuerySet)
):
    pass


class AssetApprovalSnapshot(models.Model):
    asset = models.OneToOneField(
        Asset,
        primary_key=True,
        on_delete=models.PROTECT,
        related_name="approval_snapshot",
    )
    import_run = models.ForeignKey(
        AssetApprovalImportRun,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="approval_snapshots",
    )
    schema_version = models.PositiveSmallIntegerField(default=1)
    pristine_sha256 = models.CharField(max_length=64)
    reviewed_sha256 = models.CharField(max_length=64)
    review_row_number = models.PositiveIntegerField()
    source_row_numbers = models.JSONField()
    was_duplicate = models.BooleanField()
    approved_values = models.JSONField()
    review_note = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    objects = AssetApprovalSnapshotManager()

    class Meta:
        base_manager_name = "objects"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(schema_version=1),
                name="assets_approval_schema_v1",
            ),
            models.CheckConstraint(
                condition=models.Q(review_row_number__gt=0),
                name="assets_approval_review_row_positive",
            ),
        ]

    def full_clean(self, exclude=None, validate_unique=True, validate_constraints=True):
        errors = {}
        for field_name in ("schema_version", "review_row_number"):
            value = getattr(self, field_name)
            if not isinstance(value, int) or isinstance(value, bool):
                errors[field_name] = "必须是非布尔整数。"
        if errors:
            raise ValidationError(errors)
        return super().full_clean(
            exclude=exclude,
            validate_unique=validate_unique,
            validate_constraints=validate_constraints,
        )

    def clean(self):
        super().clean()
        errors = {}

        for field_name in ("pristine_sha256", "reviewed_sha256"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
                errors[field_name] = "必须是 64 位小写十六进制 SHA-256。"

        rows = self.source_row_numbers
        rows_are_valid = (
            isinstance(rows, list)
            and bool(rows)
            and all(isinstance(row, int) and not isinstance(row, bool) and row > 0 for row in rows)
            and all(previous < current for previous, current in zip(rows, rows[1:]))
        )
        if not rows_are_valid:
            errors["source_row_numbers"] = "必须是严格递增的正整数列表。"

        if self.schema_version != APPROVAL_SCHEMA_VERSION:
            errors["schema_version"] = "只支持批准证据 schema version 1。"

        try:
            validate_approved_values(self.approved_values)
        except ValidationError as exc:
            errors["approved_values"] = exc.messages
        else:
            approved_asset_id = self.approved_values["values"][0]
            approved_asset_text = approved_literal_text(approved_asset_id)
            if not approved_asset_text:
                errors["approved_values"] = "批准 Asset ID 不能为空。"
            elif self.asset_id is not None:
                approved_key = normalize_asset_code(approved_asset_text)
                asset_key = (
                    Asset.objects.filter(pk=self.asset_id)
                    .values_list("asset_code_key", flat=True)
                    .first()
                )
                if asset_key is not None and approved_key != asset_key:
                    errors["approved_values"] = "批准 Asset ID 与资产不一致。"

            approved_review_note = self.approved_values["values"][14]
            normalized_review_note = approved_literal_text(approved_review_note)
            if normalized_review_note != self.review_note:
                errors["review_note"] = "审核备注与批准证据不一致。"

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("批准证据快照创建后不可修改。")
        if kwargs.get("force_update") or kwargs.get("update_fields") is not None:
            raise ValidationError("批准证据快照首次保存不接受更新选项。")
        database = kwargs.get("using") or self._state.db
        existing = type(self).objects.using(database).filter(pk=self.pk).exists()
        if existing:
            raise ValidationError({"asset": "该资产已存在批准证据快照。"})
        self.full_clean()
        kwargs["force_insert"] = True
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("批准证据快照不可删除。")



class AssetImportBatch(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "处理中"
        SUCCESS = "success", "成功"
        FAILED = "failed", "失败"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    uploaded_filename = models.TextField()
    status = models.CharField(max_length=10, choices=Status.choices)
    imported_count = models.PositiveIntegerField(default=0)
    issue_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)


class AssetImportIssue(models.Model):
    batch = models.ForeignKey(
        AssetImportBatch,
        on_delete=models.CASCADE,
        related_name="issues",
    )
    row_number = models.PositiveIntegerField(null=True, blank=True)
    field_name = models.CharField(max_length=255, blank=True)
    original_value = models.TextField(blank=True)
    reason = models.TextField()
