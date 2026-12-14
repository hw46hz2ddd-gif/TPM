import uuid

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models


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
