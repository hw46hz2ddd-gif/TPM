"""Catalog and template history. Only the service layer uses the private writer."""

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from .checklist_catalog import ChecklistCadence, ChecklistResponsible


class _HistoryQuerySet(models.QuerySet):
    def _deny(self, *args, **kwargs):
        raise ValidationError("历史记录仅允许通过服务写入。")

    update = delete = bulk_create = bulk_update = update_or_create = _deny


class _History(models.Model):
    objects = _HistoryQuerySet.as_manager()
    _writer = models.Manager()

    class Meta:
        abstract = True
        base_manager_name = "objects"
        default_manager_name = "objects"

    def save(self, *args, **kwargs):
        raise ValidationError("历史记录仅允许通过服务写入。")

    def delete(self, *args, **kwargs):
        raise ValidationError("历史记录不可删除。")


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


class MaintenanceTemplate(_History):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)


class TemplateVersion(_History):
    """An immutable draft. A version number conveys no approval or activation."""

    template = models.ForeignKey(MaintenanceTemplate, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    catalog = models.ForeignKey(CatalogVersion, on_delete=models.PROTECT, related_name="+")
    review = models.ForeignKey(CatalogReview, on_delete=models.PROTECT, related_name="+")
    name = models.TextField()
    scope = models.TextField()
    source_ref = models.TextField()
    source_version = models.TextField()
    reason = models.TextField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    item_count = models.PositiveIntegerField()

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["template", "number"], name="template_unique_number"),
            models.CheckConstraint(condition=models.Q(number__gt=0), name="template_positive_number"),
            models.CheckConstraint(condition=models.Q(item_count__gt=0), name="template_has_items"),
        ]


class TemplateItem(_History):
    version = models.ForeignKey(TemplateVersion, on_delete=models.PROTECT, related_name="items")
    position = models.PositiveIntegerField()
    catalog_item = models.ForeignKey(CatalogItem, on_delete=models.PROTECT, related_name="+")
    acceptance = models.TextField()
    step_count = models.PositiveIntegerField()

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["version", "catalog_item"], name="template_unique_item"),
            models.UniqueConstraint(fields=["version", "position"], name="template_item_position"),
            models.CheckConstraint(condition=models.Q(position__gt=0), name="template_positive_item"),
            models.CheckConstraint(condition=models.Q(step_count__gt=0), name="template_has_steps"),
        ]


class TemplateStep(_History):
    item = models.ForeignKey(TemplateItem, on_delete=models.PROTECT, related_name="steps")
    position = models.PositiveIntegerField()
    action = models.TextField()
    standard = models.TextField()
    pass_criteria = models.TextField()
    result_requirement = models.TextField()

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["item", "position"], name="template_step_position"),
            models.CheckConstraint(condition=models.Q(position__gt=0), name="template_positive_step"),
        ]


class TemplateReview(_History):
    class Status(models.TextChoices):
        PENDING = "pending", "待审"
        EFFECTIVE = "effective", "生效"
        REJECTED = "rejected", "已驳回"
        SUPERSEDED = "superseded", "已替代"

    template = models.ForeignKey(MaintenanceTemplate, on_delete=models.PROTECT, related_name="reviews")
    version = models.OneToOneField(TemplateVersion, on_delete=models.PROTECT, related_name="submission")
    baseline = models.ForeignKey(TemplateVersion, null=True, on_delete=models.PROTECT, related_name="+")
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    submitted_at = models.DateTimeField(auto_now_add=True)
    reference = models.TextField()
    status = models.CharField(max_length=12, choices=Status, default=Status.PENDING)

    class Meta(_History.Meta):
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["pending", "effective", "rejected", "superseded"]),
                name="template_review_valid_status",
            ),
            models.UniqueConstraint(fields=["template"], condition=models.Q(status="pending"),
                                    name="template_one_pending"),
            models.UniqueConstraint(fields=["template"], condition=models.Q(status="effective"),
                                    name="template_one_effective"),
        ]


class TemplateDecision(_History):
    review = models.OneToOneField(TemplateReview, on_delete=models.PROTECT, related_name="decision")
    passed = models.BooleanField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(auto_now_add=True)
    reason = models.TextField()
    reference = models.TextField()


class AssetPlan(_History):
    """A single revision history shared by inspection and maintenance selections."""

    asset = models.OneToOneField("assets.Asset", on_delete=models.PROTECT, related_name="maintenance_plan")


class AssetPlanVersion(_History):
    plan = models.ForeignKey(AssetPlan, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    catalog = models.ForeignKey(CatalogVersion, on_delete=models.PROTECT, related_name="+")
    review = models.ForeignKey(CatalogReview, on_delete=models.PROTECT, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    reason = models.TextField()
    item_count = models.PositiveIntegerField()

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["plan", "number"], name="plan_unique_revision"),
            models.CheckConstraint(condition=models.Q(number__gt=0), name="plan_positive_revision"),
            models.CheckConstraint(condition=models.Q(item_count__gt=0), name="plan_has_selections"),
        ]


class AssetTask(_History):
    asset = models.ForeignKey("assets.Asset", on_delete=models.PROTECT, related_name="+")
    task_key = models.TextField()

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["asset", "task_key"], name="plan_asset_task_identity"),
        ]


class PlanItem(_History):
    version = models.ForeignKey(AssetPlanVersion, on_delete=models.PROTECT, related_name="items")
    task = models.ForeignKey(AssetTask, on_delete=models.PROTECT, related_name="+")
    template_item = models.ForeignKey(TemplateItem, on_delete=models.PROTECT, related_name="+")
    position = models.PositiveIntegerField()

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["version", "task"], name="plan_unique_task"),
            models.UniqueConstraint(fields=["version", "position"], name="plan_unique_position"),
            models.CheckConstraint(condition=models.Q(position__gt=0), name="plan_positive_position"),
        ]


class ApplicabilityReview(_History):
    version = models.ForeignKey(AssetPlanVersion, on_delete=models.PROTECT, related_name="applicability_reviews")
    number = models.PositiveIntegerField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    reason = models.TextField()
    item_count = models.PositiveIntegerField()

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["version", "number"], name="applicability_review_number"),
            models.CheckConstraint(condition=models.Q(number__gt=0), name="applicability_positive_number"),
            models.CheckConstraint(condition=models.Q(item_count__gt=0), name="applicability_has_items"),
        ]


class ApplicabilityItem(_History):
    class Status(models.TextChoices):
        PENDING = "pending", "待确认"
        APPLICABLE = "applicable", "适用"
        EXCLUDED = "excluded", "不适用"

    review = models.ForeignKey(ApplicabilityReview, on_delete=models.PROTECT, related_name="items")
    plan_item = models.ForeignKey(PlanItem, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=Status)
    note = models.TextField(blank=True)
    # Independent of origin so an inherited row cannot claim a new author by changing its FK.
    is_explicit = models.BooleanField()
    # The review that last explicitly judged this row, including an explicit return to pending.
    origin = models.ForeignKey(ApplicabilityReview, null=True, on_delete=models.PROTECT, related_name="+")

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["review", "plan_item"], name="applicability_unique_item"),
            models.CheckConstraint(
                condition=models.Q(status__in=["pending", "applicable", "excluded"]),
                name="applicability_valid_status",
            ),
        ]


class ExemptionRecord(_History):
    """Draft evidence only. Each action retains its own checked review and author."""

    class Action(models.TextChoices):
        RECORD = "record", "记录"
        CORRECT = "correct", "更正"
        RECONFIRM = "reconfirm", "重新确认"
        WITHDRAW = "withdraw", "撤回"

    version = models.ForeignKey(AssetPlanVersion, on_delete=models.PROTECT, related_name="exemptions")
    asset_uuid = models.UUIDField()
    draft_number = models.PositiveIntegerField()
    number = models.PositiveIntegerField()
    review = models.ForeignKey(ApplicabilityReview, null=True, on_delete=models.PROTECT, related_name="+")
    review_number = models.PositiveIntegerField()
    previous = models.ForeignKey("self", null=True, on_delete=models.PROTECT, related_name="+")
    action = models.CharField(max_length=10, choices=Action)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    reason = models.TextField(blank=True)
    reference = models.TextField(blank=True)
    change_reason = models.TextField()

    class Meta(_History.Meta):
        indexes = [models.Index(fields=["asset_uuid", "draft_number"], name="exemption_ownership")]
        constraints = [
            models.UniqueConstraint(fields=["version", "number"], name="exemption_unique_number"),
            models.CheckConstraint(
                condition=models.Q(draft_number__gt=0) & ~models.Q(change_reason=""),
                name="exemption_draft_and_change",
            ),
            models.CheckConstraint(
                condition=(models.Q(number=1, previous__isnull=True, action="record")
                           | models.Q(number__gt=1, previous__isnull=False)),
                name="exemption_predecessor",
            ),
            models.CheckConstraint(
                condition=(models.Q(review_number=0, review__isnull=True)
                           | models.Q(review_number__gt=0, review__isnull=False)),
                name="exemption_review_pair",
            ),
            models.CheckConstraint(
                condition=(models.Q(action="withdraw", reason="", reference="")
                           | (models.Q(action__in=["record", "correct", "reconfirm"])
                              & ~models.Q(reason="") & ~models.Q(reference=""))),
                name="exemption_action_content",
            ),
        ]


class ExemptionCounter(_History):
    """Evidence of the last committed number even if the final event disappears."""

    version = models.OneToOneField(AssetPlanVersion, on_delete=models.PROTECT, related_name="exemption_counter")
    number = models.PositiveIntegerField()

    class Meta(_History.Meta):
        constraints = [models.CheckConstraint(condition=models.Q(number__gt=0), name="exemption_counter_positive")]


class TriggerCounter(_History):
    version = models.OneToOneField(AssetPlanVersion, on_delete=models.PROTECT, related_name="trigger_counter")
    number = models.PositiveIntegerField()

    class Meta(_History.Meta):
        constraints = [models.CheckConstraint(condition=models.Q(number__gt=0), name="trigger_positive_counter")]


class TriggerBatch(_History):
    version = models.ForeignKey(AssetPlanVersion, on_delete=models.PROTECT, related_name="trigger_batches")
    asset_uuid = models.UUIDField()
    draft_number = models.PositiveIntegerField()
    number = models.PositiveIntegerField()
    review = models.ForeignKey(ApplicabilityReview, on_delete=models.PROTECT, related_name="+")
    review_number = models.PositiveIntegerField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    change_reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    item_count = models.PositiveIntegerField()

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["version", "number"], name="trigger_unique_batch"),
            models.CheckConstraint(condition=models.Q(number__gt=0, draft_number__gt=0, review_number__gt=0,
                                                       item_count__gt=0), name="trigger_positive_numbers"),
        ]


class TriggerEntry(_History):
    batch = models.ForeignKey(TriggerBatch, on_delete=models.PROTECT, related_name="entries")
    plan_item = models.ForeignKey(PlanItem, on_delete=models.PROTECT, related_name="+")
    # An origin review can cover several items. Pin the reviewed item independently.
    judgment = models.ForeignKey(ApplicabilityItem, on_delete=models.PROTECT, related_name="+")
    origin = models.ForeignKey(ApplicabilityReview, on_delete=models.PROTECT, related_name="+")
    previous = models.ForeignKey("self", on_delete=models.PROTECT, null=True, related_name="+")
    action = models.CharField(max_length=10)
    parameters = models.JSONField()

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["batch", "plan_item"], name="trigger_unique_change"),
            models.CheckConstraint(condition=models.Q(action__in=["save", "reconfirm", "clear"]),
                                   name="trigger_valid_action"),
        ]


class InspectionCounter(_History):
    version = models.OneToOneField(AssetPlanVersion, on_delete=models.PROTECT, related_name="inspection_counter")
    number = models.PositiveIntegerField()

    class Meta(_History.Meta):
        constraints = [models.CheckConstraint(condition=models.Q(number__gt=0), name="inspection_positive_counter")]


class InspectionBatch(_History):
    version = models.ForeignKey(AssetPlanVersion, on_delete=models.PROTECT, related_name="inspection_batches")
    asset_uuid = models.UUIDField()
    draft_number = models.PositiveIntegerField()
    number = models.PositiveIntegerField()
    review = models.ForeignKey(ApplicabilityReview, on_delete=models.PROTECT, related_name="+")
    review_number = models.PositiveIntegerField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    change_reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    item_count = models.PositiveIntegerField()

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["version", "number"], name="inspection_unique_batch"),
            models.CheckConstraint(condition=models.Q(number__gt=0, draft_number__gt=0, review_number__gt=0,
                                                       item_count__gt=0), name="inspection_positive_numbers"),
        ]


class InspectionEntry(_History):
    batch = models.ForeignKey(InspectionBatch, on_delete=models.PROTECT, related_name="entries")
    plan_item = models.ForeignKey(PlanItem, on_delete=models.PROTECT, related_name="+")
    # An origin review can cover several items. Pin the reviewed item independently.
    judgment = models.ForeignKey(ApplicabilityItem, on_delete=models.PROTECT, related_name="+")
    origin = models.ForeignKey(ApplicabilityReview, on_delete=models.PROTECT, related_name="+")
    previous = models.ForeignKey("self", on_delete=models.PROTECT, null=True, related_name="+")
    action = models.CharField(max_length=10)
    parameters = models.JSONField()

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["batch", "plan_item"], name="inspection_unique_change"),
            models.CheckConstraint(condition=models.Q(action__in=["save", "reconfirm", "clear"]),
                                   name="inspection_valid_action"),
        ]


class _SimulationHistory(_History):
    class Meta(_History.Meta):
        abstract = True

    def save_base(self, *args, **kwargs):
        raise ValidationError("模拟送审记录仅允许通过服务写入。")


class PlanReviewCounter(_SimulationHistory):
    """Independent high-water mark across all selections of an asset."""
    plan = models.OneToOneField(AssetPlan, on_delete=models.PROTECT, related_name="simulation_counter")
    asset_uuid = models.UUIDField(unique=True)
    number = models.PositiveIntegerField()

    class Meta(_History.Meta):
        constraints = [models.CheckConstraint(condition=models.Q(number__gt=0), name="simulation_positive_counter")]


class PlanReviewRound(_SimulationHistory):
    """The submission is immutable. Only the guarded pending-to-terminal transition changes state."""
    plan = models.ForeignKey(AssetPlan, on_delete=models.PROTECT, related_name="simulations")
    version = models.ForeignKey(AssetPlanVersion, on_delete=models.PROTECT, related_name="+")
    asset_uuid = models.UUIDField(db_index=True)
    draft_number = models.PositiveIntegerField()
    number = models.PositiveIntegerField()
    state = models.CharField(max_length=8)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    submitted_at = models.DateTimeField(auto_now_add=True)
    payload = models.JSONField()
    digest = models.CharField(max_length=64)

    class Meta(_History.Meta):
        constraints = [
            models.UniqueConstraint(fields=["plan", "number"], name="simulation_round_number"),
            models.UniqueConstraint(fields=["plan"], condition=models.Q(state="pending"),
                                    name="simulation_one_pending"),
            models.CheckConstraint(condition=models.Q(number__gt=0, draft_number__gt=0,
                                                       state__in=["pending", "returned", "checked"]),
                                   name="simulation_valid_round"),
        ]


class PlanReviewDecision(_SimulationHistory):
    round = models.OneToOneField(PlanReviewRound, on_delete=models.PROTECT, related_name="decision")
    asset_uuid = models.UUIDField(db_index=True)
    number = models.PositiveIntegerField()
    action = models.CharField(max_length=8)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(auto_now_add=True)
    note = models.TextField(blank=True)

    class Meta(_History.Meta):
        constraints = [
            models.CheckConstraint(condition=models.Q(number__gt=0) & (
                models.Q(action="checked") | (models.Q(action="returned") & ~models.Q(note=""))
            ), name="simulation_valid_decision"),
        ]
