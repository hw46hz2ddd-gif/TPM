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
