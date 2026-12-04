import django.db.models.deletion
from django.db import migrations, models


def backfill_repair_details(apps, schema_editor):
    WorkOrder = apps.get_model("workorders", "WorkOrder")
    RepairDetails = apps.get_model("workorders", "RepairDetails")
    RepairDetails.objects.bulk_create(
        RepairDetails(work_order_id=work_order_id)
        for work_order_id in WorkOrder.objects.filter(
            order_type="repair"
        ).values_list("pk", flat=True)
    )


class Migration(migrations.Migration):
    dependencies = [
        ("workorders", "0002_workorder_state_version"),
    ]

    operations = [
        migrations.CreateModel(
            name="RepairDetails",
            fields=[
                (
                    "work_order",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        primary_key=True,
                        related_name="repair_details",
                        serialize=False,
                        to="workorders.workorder",
                    ),
                ),
                ("details_version", models.PositiveBigIntegerField(default=0)),
                ("discovered_at", models.DateTimeField(blank=True, null=True)),
                (
                    "occurrence_status",
                    models.CharField(
                        blank=True,
                        choices=[("", "尚未记录"), ("known", "已知"), ("unknown", "未知")],
                        default="",
                        max_length=10,
                    ),
                ),
                ("occurred_at", models.DateTimeField(blank=True, null=True)),
                (
                    "production_impact",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("", "尚未记录"),
                            ("not_stopped", "未停产"),
                            ("stopped", "停产"),
                        ],
                        default="",
                        max_length=12,
                    ),
                ),
                ("stopped_at", models.DateTimeField(blank=True, null=True)),
                ("recovered_at", models.DateTimeField(blank=True, null=True)),
                ("repair_actions", models.TextField(blank=True, default="")),
                ("treatment_result", models.TextField(blank=True, default="")),
                (
                    "cause_status",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("", "尚未记录"),
                            ("identified", "已查明"),
                            ("pending_analysis", "未查明/待分析"),
                        ],
                        default="",
                        max_length=16,
                    ),
                ),
                ("failure_cause", models.TextField(blank=True, default="")),
                (
                    "equipment_status",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("", "尚未记录"),
                            ("restored", "已恢复"),
                            ("not_restored", "未恢复"),
                        ],
                        default="",
                        max_length=12,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
        ),
        migrations.AddConstraint(
            model_name="repairdetails",
            constraint=models.CheckConstraint(
                condition=models.Q(occurrence_status__in=("", "known", "unknown")),
                name="workorders_repair_occurrence_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="repairdetails",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(occurrence_status="known", occurred_at__isnull=False)
                    | models.Q(
                        occurrence_status__in=("", "unknown"),
                        occurred_at__isnull=True,
                    )
                ),
                name="workorders_repair_occurrence_time_matches_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="repairdetails",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(occurred_at__isnull=True)
                    | models.Q(discovered_at__isnull=True)
                    | models.Q(occurred_at__lte=models.F("discovered_at"))
                ),
                name="workorders_repair_occurrence_not_after_discovery",
            ),
        ),
        migrations.AddConstraint(
            model_name="repairdetails",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    production_impact__in=("", "not_stopped", "stopped")
                ),
                name="workorders_repair_production_impact_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="repairdetails",
            constraint=models.CheckConstraint(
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
        ),
        migrations.AddConstraint(
            model_name="repairdetails",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(stopped_at__isnull=True)
                    | models.Q(recovered_at__isnull=True)
                    | models.Q(recovered_at__gte=models.F("stopped_at"))
                ),
                name="workorders_repair_recovery_not_before_stop",
            ),
        ),
        migrations.AddConstraint(
            model_name="repairdetails",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    cause_status__in=("", "identified", "pending_analysis")
                ),
                name="workorders_repair_cause_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="repairdetails",
            constraint=models.CheckConstraint(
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
        ),
        migrations.AddConstraint(
            model_name="repairdetails",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    equipment_status__in=("", "restored", "not_restored")
                ),
                name="workorders_repair_equipment_status_valid",
            ),
        ),
        migrations.RunPython(backfill_repair_details, migrations.RunPython.noop),
    ]
