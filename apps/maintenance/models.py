"""Append-only catalog history. Only the service layer uses the private writer."""

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from .checklist_catalog import ChecklistCadence, ChecklistResponsible


class _HistoryQuerySet(models.QuerySet):
    def _deny(self, *args, **kwargs):
        raise ValidationError("目录历史仅允许通过服务写入。")

    update = delete = bulk_create = bulk_update = update_or_create = _deny


class _History(models.Model):
    objects = _HistoryQuerySet.as_manager()
    _writer = models.Manager()

    class Meta:
        abstract = True
        base_manager_name = "objects"
        default_manager_name = "objects"

    def save(self, *args, **kwargs):
        raise ValidationError("目录历史仅允许通过服务写入。")

    def delete(self, *args, **kwargs):
        raise ValidationError("目录历史不可删除。")


class CatalogVersion(_History):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sha256 = models.CharField(max_length=64)
    parser_version = models.CharField(max_length=64)
    source_ref = models.TextField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["sha256", "parser_version"], name="catalog_unique_content"),
        ]


class CatalogItem(_History):
    version = models.ForeignKey(CatalogVersion, on_delete=models.PROTECT, related_name="items")
    task_id = models.TextField()
    task_key = models.TextField()
    description_cn = models.TextField()
    responsible = models.CharField(max_length=16, choices=[(r.value, r.name) for r in ChecklistResponsible])
    cadence = models.CharField(max_length=16, choices=[(c.value, c.name) for c in ChecklistCadence])
    sheet_name = models.TextField()
    source_row_number = models.PositiveIntegerField()

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["version", "task_key"], name="catalog_unique_item"),
            models.CheckConstraint(condition=models.Q(source_row_number__gt=0), name="catalog_positive_row"),
            models.CheckConstraint(condition=models.Q(responsible__in=[r.value for r in ChecklistResponsible]),
                                   name="catalog_valid_role"),
            models.CheckConstraint(condition=models.Q(cadence__in=[c.value for c in ChecklistCadence]),
                                   name="catalog_valid_cadence"),
        ]


class CatalogReview(_History):
    class Status(models.TextChoices):
        PENDING = "pending", "待审"
        APPROVED = "approved", "已通过"
        REJECTED = "rejected", "已驳回"

    version = models.ForeignKey(CatalogVersion, on_delete=models.PROTECT, related_name="reviews")
    round_no = models.PositiveIntegerField()
    identity_rule = models.PositiveSmallIntegerField(null=True)
    baseline = models.ForeignKey("CatalogDecision", null=True, on_delete=models.PROTECT, related_name="+")
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    submitted_at = models.DateTimeField(auto_now_add=True)
    reference = models.TextField()
    status = models.CharField(max_length=12, choices=Status, default=Status.PENDING)

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["version", "round_no"], name="catalog_unique_round"),
            models.UniqueConstraint(fields=["version"], condition=models.Q(status="pending"),
                                    name="catalog_one_pending"),
            models.CheckConstraint(condition=models.Q(round_no__gt=0), name="catalog_positive_round"),
            models.CheckConstraint(condition=models.Q(status__in=["pending", "approved", "rejected"]),
                                   name="catalog_valid_status"),
        ]


class CatalogDecision(_History):
    class Stage(models.TextChoices):
        ENGINEERING = "engineering", "工程复核"
        BUSINESS = "business", "业务批准"

    review = models.ForeignKey(CatalogReview, on_delete=models.PROTECT, related_name="decisions")
    stage = models.CharField(max_length=16, choices=Stage)
    passed = models.BooleanField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(auto_now_add=True)
    reference = models.TextField()
    reason = models.TextField()

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["review", "stage"], name="catalog_unique_stage"),
            models.CheckConstraint(condition=models.Q(stage__in=["engineering", "business"]),
                                   name="catalog_valid_stage"),
        ]


class CatalogAdjudication(_History):
    class Outcome(models.TextChoices):
        SAME_TASK = "same_task", "同一任务"
        INDEPENDENT = "independent", "独立任务"
        REUSED = "reused", "确认复用"
        RENUMBERED = "renumbered", "确认改号"

    review = models.ForeignKey(CatalogReview, on_delete=models.PROTECT, related_name="adjudications")
    case_key = models.CharField(max_length=64)
    kind = models.CharField(max_length=16)
    outcome = models.CharField(max_length=16, choices=Outcome)
    sources = models.JSONField()
    pairs = models.JSONField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(auto_now_add=True)
    reason = models.TextField()
    reference = models.TextField()

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["review", "case_key"], name="catalog_unique_finding"),
            models.CheckConstraint(
                condition=(
                    models.Q(kind="same_id", outcome__in=["same_task", "reused"])
                    | models.Q(kind="renumber", outcome__in=["independent", "renumbered"])
                    | models.Q(kind="manual", outcome__in=["reused", "renumbered"])
                ),
                name="catalog_valid_finding",
            ),
        ]
