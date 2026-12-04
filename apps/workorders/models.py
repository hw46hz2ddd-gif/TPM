import uuid

from django.conf import settings
from django.db import models

from apps.assets.models import Asset


class WorkOrder(models.Model):
    class OrderType(models.TextChoices):
        MAINTENANCE = "maintenance", "维护"
        REPAIR = "repair", "维修"
        RECTIFICATION = "rectification", "整改"

    class Status(models.TextChoices):
        PENDING = "pending", "待处理"
        IN_PROGRESS = "in_progress", "处理中"
        AWAITING_ACCEPTANCE = "awaiting_acceptance", "待验收"
        CLOSED = "closed", "已关闭"
        WITHDRAWN = "withdrawn", "已撤销"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    asset = models.ForeignKey(
        Asset,
        on_delete=models.PROTECT,
        related_name="work_orders",
    )
    order_type = models.CharField(max_length=20, choices=OrderType.choices)
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.PENDING,
    )
    state_version = models.PositiveBigIntegerField(default=0)
    execution_completed_at = models.DateTimeField(null=True, blank=True)
    accepted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="accepted_work_orders",
        null=True,
        blank=True,
    )
    accepted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "id")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    order_type__in=("maintenance", "repair", "rectification")
                ),
                name="workorders_order_type_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status__in=(
                        "pending",
                        "in_progress",
                        "awaiting_acceptance",
                        "closed",
                        "withdrawn",
                    )
                ),
                name="workorders_status_valid",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(status__in=("awaiting_acceptance", "closed"))
                    | models.Q(execution_completed_at__isnull=False)
                ),
                name="workorders_execution_completion_required",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        status="closed",
                        accepted_by__isnull=False,
                        accepted_at__isnull=False,
                    )
                    | (
                        ~models.Q(status="closed")
                        & models.Q(accepted_by__isnull=True, accepted_at__isnull=True)
                    )
                ),
                name="workorders_acceptance_matches_closed",
            ),
        ]


class RepairDetails(models.Model):
    class OccurrenceStatus(models.TextChoices):
        UNRECORDED = "", "尚未记录"
        KNOWN = "known", "已知"
        UNKNOWN = "unknown", "未知"

    class ProductionImpact(models.TextChoices):
        UNRECORDED = "", "尚未记录"
        NOT_STOPPED = "not_stopped", "未停产"
        STOPPED = "stopped", "停产"

    class CauseStatus(models.TextChoices):
        UNRECORDED = "", "尚未记录"
        IDENTIFIED = "identified", "已查明"
        PENDING_ANALYSIS = "pending_analysis", "未查明/待分析"

    class EquipmentStatus(models.TextChoices):
        UNRECORDED = "", "尚未记录"
        RESTORED = "restored", "已恢复"
        NOT_RESTORED = "not_restored", "未恢复"

    work_order = models.OneToOneField(
        WorkOrder,
        on_delete=models.CASCADE,
        related_name="repair_details",
        primary_key=True,
    )
    details_version = models.PositiveBigIntegerField(default=0)
    discovered_at = models.DateTimeField(null=True, blank=True)
    occurrence_status = models.CharField(
        max_length=10,
        choices=OccurrenceStatus.choices,
        default=OccurrenceStatus.UNRECORDED,
        blank=True,
    )
    occurred_at = models.DateTimeField(null=True, blank=True)
    production_impact = models.CharField(
        max_length=12,
        choices=ProductionImpact.choices,
        default=ProductionImpact.UNRECORDED,
        blank=True,
    )
    stopped_at = models.DateTimeField(null=True, blank=True)
    recovered_at = models.DateTimeField(null=True, blank=True)
    repair_actions = models.TextField(blank=True, default="")
    treatment_result = models.TextField(blank=True, default="")
    cause_status = models.CharField(
        max_length=16,
        choices=CauseStatus.choices,
        default=CauseStatus.UNRECORDED,
        blank=True,
    )
    failure_cause = models.TextField(blank=True, default="")
    equipment_status = models.CharField(
        max_length=12,
        choices=EquipmentStatus.choices,
        default=EquipmentStatus.UNRECORDED,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(occurrence_status__in=("", "known", "unknown")),
                name="workorders_repair_occurrence_status_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        occurrence_status="known",
                        occurred_at__isnull=False,
                    )
                    | models.Q(
                        occurrence_status__in=("", "unknown"),
                        occurred_at__isnull=True,
                    )
                ),
                name="workorders_repair_occurrence_time_matches_status",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(occurred_at__isnull=True)
                    | models.Q(discovered_at__isnull=True)
                    | models.Q(occurred_at__lte=models.F("discovered_at"))
                ),
                name="workorders_repair_occurrence_not_after_discovery",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    production_impact__in=("", "not_stopped", "stopped")
                ),
                name="workorders_repair_production_impact_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        production_impact="stopped",
                        stopped_at__isnull=False,
                        recovered_at__isnull=False,
                    )
                    | models.Q(
                        production_impact__in=("", "not_stopped"),
                        stopped_at__isnull=True,
                        recovered_at__isnull=True,
                    )
                ),
                name="workorders_repair_downtime_matches_impact",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(stopped_at__isnull=True)
                    | models.Q(recovered_at__isnull=True)
                    | models.Q(recovered_at__gte=models.F("stopped_at"))
                ),
                name="workorders_repair_recovery_not_before_stop",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    cause_status__in=("", "identified", "pending_analysis")
                ),
                name="workorders_repair_cause_status_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(cause_status="identified")
                    & ~models.Q(failure_cause="")
                    | models.Q(
                        cause_status__in=("", "pending_analysis"),
                        failure_cause="",
                    )
                ),
                name="workorders_repair_cause_matches_status",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    equipment_status__in=("", "restored", "not_restored")
                ),
                name="workorders_repair_equipment_status_valid",
            ),
        ]

    @property
    def downtime_duration(self):
        if (
            self.production_impact == self.ProductionImpact.STOPPED
            and self.stopped_at is not None
            and self.recovered_at is not None
        ):
            return self.recovered_at - self.stopped_at
        return None

    @property
    def needs_cause_follow_up(self):
        return (
            self.work_order.status == WorkOrder.Status.CLOSED
            and self.cause_status == self.CauseStatus.PENDING_ANALYSIS
        )


class WorkOrderClassification(models.Model):
    class ReportSource(models.TextChoices):
        UNRECORDED = "", "尚未记录"
        MANUAL_REPORT = "manual_report", "设备报修"
        INSPECTION_FINDING = "inspection_finding", "点检/检查发现"

    class EventClassification(models.TextChoices):
        UNCLASSIFIED = "", "尚未分类"
        VALID_FAILURE = "valid_failure", "有效故障"
        INSPECTION_RECTIFICATION = "inspection_rectification", "点检整改"
        EXCLUDED = "excluded", "排除项"

    class ExclusionReason(models.TextChoices):
        NONE = "", "不适用"
        DUPLICATE = "duplicate", "重复报修"
        NO_FAULT_REPRODUCED = "no_fault_reproduced", "未复现故障/设备正常"
        DATA_ENTRY_ERROR = "data_entry_error", "录入错误"
        REPORTER_WITHDREW = "reporter_withdrew", "报修人撤回"
        REQUEST_CANCELED = "request_canceled", "需求取消"
        OTHER = "other", "其他"

    work_order = models.OneToOneField(
        WorkOrder,
        on_delete=models.CASCADE,
        related_name="classification",
        primary_key=True,
    )
    classification_version = models.PositiveBigIntegerField(default=0)
    report_source = models.CharField(
        max_length=20,
        choices=ReportSource.choices,
        default=ReportSource.UNRECORDED,
        blank=True,
    )
    reported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="reported_work_order_classifications",
        null=True,
        blank=True,
    )
    reported_at = models.DateTimeField(null=True, blank=True)
    observed_symptoms = models.TextField(blank=True, default="")
    event_classification = models.CharField(
        max_length=24,
        choices=EventClassification.choices,
        default=EventClassification.UNCLASSIFIED,
        blank=True,
    )
    exclusion_reason = models.CharField(
        max_length=24,
        choices=ExclusionReason.choices,
        default=ExclusionReason.NONE,
        blank=True,
    )
    exclusion_note = models.TextField(blank=True, default="")
    duplicate_primary = models.ForeignKey(
        WorkOrder,
        on_delete=models.PROTECT,
        related_name="duplicate_reports",
        null=True,
        blank=True,
    )
    classified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="classified_work_order_classifications",
        null=True,
        blank=True,
    )
    classified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    report_source__in=("", "manual_report", "inspection_finding")
                ),
                name="workorders_classification_report_source_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    event_classification__in=(
                        "",
                        "valid_failure",
                        "inspection_rectification",
                        "excluded",
                    )
                ),
                name="workorders_classification_event_type_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    exclusion_reason__in=(
                        "",
                        "duplicate",
                        "no_fault_reproduced",
                        "data_entry_error",
                        "reporter_withdrew",
                        "request_canceled",
                        "other",
                    )
                ),
                name="workorders_classification_exclusion_reason_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        event_classification="",
                        exclusion_reason="",
                        exclusion_note="",
                        duplicate_primary__isnull=True,
                        classified_by__isnull=True,
                        classified_at__isnull=True,
                    )
                    | models.Q(
                        event_classification__in=(
                            "valid_failure",
                            "inspection_rectification",
                        ),
                        exclusion_reason="",
                        exclusion_note="",
                        duplicate_primary__isnull=True,
                        classified_by__isnull=False,
                        classified_at__isnull=False,
                    )
                    | (
                        models.Q(
                            event_classification="excluded",
                            classified_by__isnull=False,
                            classified_at__isnull=False,
                        )
                        & ~models.Q(exclusion_reason="")
                    )
                ),
                name="workorders_classification_fields_match_event_type",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        exclusion_reason="duplicate",
                        duplicate_primary__isnull=False,
                    )
                    | (
                        ~models.Q(exclusion_reason="duplicate")
                        & models.Q(duplicate_primary__isnull=True)
                    )
                ),
                name="workorders_classification_duplicate_matches_reason",
            ),
            models.CheckConstraint(
                condition=(
                    (models.Q(exclusion_reason="other") & ~models.Q(exclusion_note=""))
                    | (
                        ~models.Q(exclusion_reason="other")
                        & models.Q(exclusion_note="")
                    )
                ),
                name="workorders_classification_note_matches_reason",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(duplicate_primary__isnull=True)
                    | ~models.Q(duplicate_primary=models.F("work_order"))
                ),
                name="workorders_classification_not_self_duplicate",
            ),
        ]

    @property
    def is_valid_failure(self):
        return (
            self.event_classification
            == self.EventClassification.VALID_FAILURE
        )

    @property
    def is_inspection_rectification(self):
        return (
            self.event_classification
            == self.EventClassification.INSPECTION_RECTIFICATION
        )

    @property
    def is_excluded(self):
        return self.event_classification == self.EventClassification.EXCLUDED


class WorkOrderStateEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    work_order = models.ForeignKey(
        WorkOrder,
        on_delete=models.CASCADE,
        related_name="state_events",
    )
    from_status = models.CharField(max_length=24, blank=True)
    to_status = models.CharField(max_length=24)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="work_order_state_events",
        null=True,
        blank=True,
    )
    reason = models.TextField(blank=True)
    execution_completed_at = models.DateTimeField(null=True, blank=True)
    occurred_at = models.DateTimeField()

    class Meta:
        ordering = ("occurred_at", "id")
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(from_status="", to_status=WorkOrder.Status.PENDING)
                    | models.Q(
                        from_status=WorkOrder.Status.PENDING,
                        to_status=WorkOrder.Status.IN_PROGRESS,
                    )
                    | models.Q(
                        from_status=WorkOrder.Status.PENDING,
                        to_status=WorkOrder.Status.WITHDRAWN,
                    )
                    | models.Q(
                        from_status=WorkOrder.Status.IN_PROGRESS,
                        to_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
                    )
                    | models.Q(
                        from_status=WorkOrder.Status.IN_PROGRESS,
                        to_status=WorkOrder.Status.WITHDRAWN,
                    )
                    | models.Q(
                        from_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
                        to_status=WorkOrder.Status.IN_PROGRESS,
                    )
                    | models.Q(
                        from_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
                        to_status=WorkOrder.Status.CLOSED,
                    )
                ),
                name="workorders_event_transition_valid",
            ),
            models.CheckConstraint(
                condition=(
                    (
                        ~models.Q(to_status=WorkOrder.Status.WITHDRAWN)
                        & ~models.Q(
                            from_status=WorkOrder.Status.AWAITING_ACCEPTANCE,
                            to_status=WorkOrder.Status.IN_PROGRESS,
                        )
                    )
                    | ~models.Q(reason="")
                ),
                name="workorders_event_reason_required",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(from_status="", to_status=WorkOrder.Status.PENDING)
                    | models.Q(actor__isnull=False)
                ),
                name="workorders_event_actor_required",
            ),
        ]

    def save(self, *args, **kwargs):
        self.reason = (self.reason or "").strip()
        super().save(*args, **kwargs)
