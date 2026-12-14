import re
import uuid

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models

from apps.assets.services.asset_approval_evidence import (
    APPROVAL_SCHEMA_VERSION,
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

    def clean(self):
        super().clean()
        if self.parent_id is None:
            return

        seen = {self.pk}
        parent_id = self.parent_id
        while parent_id is not None:
            if parent_id in seen:
                raise ValidationError({"parent": "父资产关系不能形成循环。"})
            seen.add(parent_id)
            parent_id = (
                type(self).objects.filter(pk=parent_id)
                .values_list("parent_id", flat=True)
                .first()
            )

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
            if approved_asset_id["type"] != "string" or not approved_asset_id["value"].strip():
                errors["approved_values"] = "批准 Asset ID 必须是非空字符串。"
            elif self.asset_id is not None:
                approved_key = normalize_asset_code(approved_asset_id["value"])
                asset_key = (
                    Asset.objects.filter(pk=self.asset_id)
                    .values_list("asset_code_key", flat=True)
                    .first()
                )
                if asset_key is not None and approved_key != asset_key:
                    errors["approved_values"] = "批准 Asset ID 与资产不一致。"

            approved_review_note = self.approved_values["values"][14]
            if approved_review_note["type"] == "blank":
                normalized_review_note = ""
            elif approved_review_note["type"] == "string":
                normalized_review_note = approved_review_note["value"].strip()
            else:
                normalized_review_note = None
                errors["approved_values"] = "审核备注必须是空值或字符串。"
            if normalized_review_note is not None and normalized_review_note != self.review_note:
                errors["review_note"] = "审核备注与批准证据不一致。"

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("批准证据快照创建后不可修改。")
        database = kwargs.get("using") or self._state.db
        existing = type(self).objects.using(database).filter(pk=self.pk).exists()
        if existing:
            raise ValidationError({"asset": "该资产已存在批准证据快照。"})
        self.full_clean()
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
