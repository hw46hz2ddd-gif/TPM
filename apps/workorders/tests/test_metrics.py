from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.assets.models import Asset
from apps.workorders.models import RepairDetails, WorkOrder, WorkOrderClassification
from apps.workorders.services.metrics import DowntimeDataStatus, query_failure_metrics


class FailureMetricsTests(TestCase):
    def setUp(self):
        self.actor = get_user_model().objects.create_user(username="metrics-reviewer")
        self.asset = self.create_asset(
            asset_code="Metrics-Pump-A",
            production_line="Line-A",
        )
        self.period_start = datetime(2026, 12, 1, tzinfo=UTC)
        self.period_end = datetime(2026, 12, 2, tzinfo=UTC)

    def create_asset(self, *, asset_code, production_line):
        return Asset.objects.create(
            asset_code=asset_code,
            name=f"{asset_code} name",
            model="M-100",
            location="Room 1",
            commissioning_year=2024,
            owner_name="Li Wei",
            production_line=production_line,
        )

    def create_failure(
        self,
        *,
        asset=None,
        order_type=WorkOrder.OrderType.REPAIR,
        status=WorkOrder.Status.PENDING,
        occurrence_status=RepairDetails.OccurrenceStatus.KNOWN,
        occurred_at=None,
        discovered_at=None,
        with_details=True,
        production_impact=RepairDetails.ProductionImpact.UNRECORDED,
        stopped_at=None,
        recovered_at=None,
        event_classification=(
            WorkOrderClassification.EventClassification.VALID_FAILURE
        ),
        exclusion_reason=WorkOrderClassification.ExclusionReason.NONE,
        duplicate_primary=None,
    ):
        work_order_values = {
            "asset": asset or self.asset,
            "order_type": order_type,
            "status": status,
        }
        if status == WorkOrder.Status.CLOSED:
            work_order_values.update(
                execution_completed_at=self.period_start,
                accepted_by=self.actor,
                accepted_at=self.period_start,
            )
        work_order = WorkOrder.objects.create(**work_order_values)
        WorkOrderClassification.objects.create(
            work_order=work_order,
            report_source=WorkOrderClassification.ReportSource.MANUAL_REPORT,
            reported_by=self.actor,
            reported_at=self.period_start,
            observed_symptoms="abnormal vibration",
            event_classification=event_classification,
            exclusion_reason=exclusion_reason,
            duplicate_primary=duplicate_primary,
            classified_by=self.actor,
            classified_at=self.period_start,
        )
        if with_details:
            RepairDetails.objects.create(
                work_order=work_order,
                discovered_at=discovered_at,
                occurrence_status=occurrence_status,
                occurred_at=occurred_at,
                production_impact=production_impact,
                stopped_at=stopped_at,
                recovered_at=recovered_at,
            )
        return work_order

    def query(self, **overrides):
        values = {
            "period_start": self.period_start,
            "period_end": self.period_end,
        }
        values.update(overrides)
        return query_failure_metrics(**values)

    def test_rejects_naive_or_non_increasing_periods(self):
        naive_start = self.period_start.replace(tzinfo=None)
        naive_end = self.period_end.replace(tzinfo=None)

        invalid_periods = (
            (naive_start, self.period_end),
            (self.period_start, naive_end),
            (self.period_start, self.period_start),
            (self.period_end, self.period_start),
        )
        for period_start, period_end in invalid_periods:
            with self.subTest(period_start=period_start, period_end=period_end):
                with self.assertRaises(ValueError):
                    query_failure_metrics(
                        period_start=period_start,
                        period_end=period_end,
                    )

    def test_rejects_non_datetime_period_endpoints(self):
        invalid_values = (None, "2026-12-01", date(2026, 12, 1), 0)

        for field_name in ("period_start", "period_end"):
            for invalid_value in invalid_values:
                with self.subTest(
                    field_name=field_name,
                    invalid_value=invalid_value,
                ):
                    values = {
                        "period_start": self.period_start,
                        "period_end": self.period_end,
                        field_name: invalid_value,
                    }
                    with self.assertRaises(ValueError):
                        query_failure_metrics(**values)

    def test_compares_repeated_hour_period_endpoints_by_instant(self):
        eastern = ZoneInfo("America/New_York")
        first_occurrence = datetime(
            2026,
            11,
            1,
            1,
            30,
            tzinfo=eastern,
            fold=0,
        )
        second_occurrence = datetime(
            2026,
            11,
            1,
            1,
            30,
            tzinfo=eastern,
            fold=1,
        )

        try:
            report = query_failure_metrics(
                period_start=first_occurrence,
                period_end=second_occurrence,
            )
        except ValueError as exc:
            self.fail(f"valid repeated-hour window was rejected: {exc}")

        self.assertIs(report.period_start, first_occurrence)
        self.assertIs(report.period_end, second_occurrence)
        with self.assertRaises(ValueError):
            query_failure_metrics(
                period_start=second_occurrence,
                period_end=first_occurrence,
            )

    def test_known_occurrence_uses_occurred_at_and_half_open_boundary(self):
        included = self.create_failure(
            occurred_at=self.period_start,
            discovered_at=self.period_start,
        )
        self.create_failure(
            occurred_at=self.period_end,
            discovered_at=self.period_end,
        )

        report = self.query()

        self.assertEqual(report.valid_failure_count, 1)
        self.assertEqual(
            [event.work_order_id for event in report.events],
            [included.pk],
        )
        self.assertEqual(report.events[0].event_at, self.period_start)

    def test_unknown_occurrence_uses_discovered_at_but_unrecorded_is_unattributed(
        self,
    ):
        discovered_at = self.period_start.replace(hour=8)
        included = self.create_failure(
            occurrence_status=RepairDetails.OccurrenceStatus.UNKNOWN,
            discovered_at=discovered_at,
        )
        unknown_without_discovery = self.create_failure(
            occurrence_status=RepairDetails.OccurrenceStatus.UNKNOWN,
        )
        unrecorded = self.create_failure(
            occurrence_status=RepairDetails.OccurrenceStatus.UNRECORDED,
            discovered_at=self.period_start.replace(hour=9),
        )

        report = self.query()

        self.assertEqual(
            [event.work_order_id for event in report.events],
            [included.pk],
        )
        self.assertEqual(report.events[0].event_at, discovered_at)
        self.assertEqual(
            {event.work_order_id for event in report.unattributed_events},
            {unknown_without_discovery.pk, unrecorded.pk},
        )
        self.assertTrue(
            all(event.event_at is None for event in report.unattributed_events)
        )

    def test_counts_open_valid_failure_and_excludes_withdrawn_order(self):
        open_failure = self.create_failure(
            occurred_at=self.period_start.replace(hour=8),
            discovered_at=self.period_start.replace(hour=9),
        )
        closed_failure = self.create_failure(
            status=WorkOrder.Status.CLOSED,
            occurred_at=self.period_start.replace(hour=10),
            discovered_at=self.period_start.replace(hour=11),
        )
        self.create_failure(
            status=WorkOrder.Status.WITHDRAWN,
            occurred_at=self.period_start.replace(hour=12),
            discovered_at=self.period_start.replace(hour=13),
        )

        report = self.query()

        self.assertEqual(
            {event.work_order_id for event in report.events},
            {open_failure.pk, closed_failure.pk},
        )
        self.assertEqual(report.valid_failure_count, len(report.events))

    def test_excludes_duplicate_misreport_planned_maintenance_and_rectification(
        self,
    ):
        event_at = self.period_start.replace(hour=8)
        included = self.create_failure(
            occurred_at=event_at,
            discovered_at=event_at,
        )
        self.create_failure(
            occurred_at=event_at,
            discovered_at=event_at,
            event_classification=(
                WorkOrderClassification.EventClassification.EXCLUDED
            ),
            exclusion_reason=WorkOrderClassification.ExclusionReason.DUPLICATE,
            duplicate_primary=included,
        )
        for reason in (
            WorkOrderClassification.ExclusionReason.NO_FAULT_REPRODUCED,
            WorkOrderClassification.ExclusionReason.DATA_ENTRY_ERROR,
        ):
            self.create_failure(
                occurred_at=event_at,
                discovered_at=event_at,
                event_classification=(
                    WorkOrderClassification.EventClassification.EXCLUDED
                ),
                exclusion_reason=reason,
            )
        for order_type in (
            WorkOrder.OrderType.MAINTENANCE,
            WorkOrder.OrderType.RECTIFICATION,
        ):
            self.create_failure(
                order_type=order_type,
                occurred_at=event_at,
                discovered_at=event_at,
            )

        report = self.query()

        self.assertEqual(
            [event.work_order_id for event in report.events],
            [included.pk],
        )

    def test_filters_by_asset_and_production_line_exactly(self):
        second_asset = self.create_asset(
            asset_code="Metrics-Pump-B",
            production_line="Line-A",
        )
        case_variant_asset = self.create_asset(
            asset_code="Metrics-Pump-C",
            production_line="line-a",
        )
        first = self.create_failure(
            occurred_at=self.period_start.replace(hour=8),
            discovered_at=self.period_start.replace(hour=8),
        )
        second = self.create_failure(
            asset=second_asset,
            occurred_at=self.period_start.replace(hour=9),
            discovered_at=self.period_start.replace(hour=9),
        )
        self.create_failure(
            asset=case_variant_asset,
            occurred_at=self.period_start.replace(hour=10),
            discovered_at=self.period_start.replace(hour=10),
        )

        asset_report = self.query(asset_id=second_asset.pk)
        line_report = self.query(production_line="Line-A")

        self.assertEqual(
            [event.work_order_id for event in asset_report.events],
            [second.pk],
        )
        self.assertEqual(
            [event.work_order_id for event in line_report.events],
            [first.pk, second.pk],
        )

    def test_combines_asset_and_production_line_filters_for_attributed_and_unattributed_rows(
        self,
    ):
        other_asset = self.create_asset(
            asset_code="Metrics-Pump-D",
            production_line="Line-B",
        )
        included = self.create_failure(
            occurred_at=self.period_start.replace(hour=8),
            discovered_at=self.period_start.replace(hour=8),
        )
        included_unattributed = self.create_failure(
            occurrence_status=RepairDetails.OccurrenceStatus.UNRECORDED,
            discovered_at=self.period_start.replace(hour=9),
        )
        self.create_failure(
            asset=other_asset,
            occurred_at=self.period_start.replace(hour=10),
            discovered_at=self.period_start.replace(hour=10),
        )
        self.create_failure(
            asset=other_asset,
            occurrence_status=RepairDetails.OccurrenceStatus.UNRECORDED,
            discovered_at=self.period_start.replace(hour=11),
        )

        report = self.query(
            asset_id=self.asset.pk,
            production_line="Line-A",
        )

        self.assertEqual(
            [event.work_order_id for event in report.events],
            [included.pk],
        )
        self.assertEqual(
            [event.work_order_id for event in report.unattributed_events],
            [included_unattributed.pk],
        )
        self.assertEqual(report.valid_failure_count, len(report.events))
        self.assertEqual(
            report.unattributed_failure_count,
            len(report.unattributed_events),
        )

    def test_mismatched_asset_and_production_line_filters_return_empty_report(self):
        other_asset = self.create_asset(
            asset_code="Metrics-Pump-E",
            production_line="Line-B",
        )
        self.create_failure(
            occurred_at=self.period_start.replace(hour=8),
            discovered_at=self.period_start.replace(hour=8),
        )
        self.create_failure(
            occurrence_status=RepairDetails.OccurrenceStatus.UNRECORDED,
            discovered_at=self.period_start.replace(hour=9),
        )
        self.create_failure(
            asset=other_asset,
            occurred_at=self.period_start.replace(hour=10),
            discovered_at=self.period_start.replace(hour=10),
        )
        self.create_failure(
            asset=other_asset,
            occurrence_status=RepairDetails.OccurrenceStatus.UNRECORDED,
            discovered_at=self.period_start.replace(hour=11),
        )

        report = self.query(
            asset_id=self.asset.pk,
            production_line="Line-B",
        )

        self.assertEqual(report.events, ())
        self.assertEqual(report.unattributed_events, ())
        self.assertEqual(report.valid_failure_count, 0)
        self.assertEqual(report.unattributed_failure_count, 0)
        self.assertEqual(report.total_unplanned_downtime, timedelta(0))
        self.assertEqual(report.missing_downtime_count, 0)

    def test_sums_complete_stopped_durations_from_window_events(self):
        later = self.create_failure(
            occurred_at=self.period_start.replace(hour=10),
            discovered_at=self.period_start.replace(hour=10),
            production_impact=RepairDetails.ProductionImpact.STOPPED,
            stopped_at=self.period_start.replace(hour=10),
            recovered_at=self.period_start.replace(hour=10, minute=30),
        )
        earlier = self.create_failure(
            occurred_at=self.period_start.replace(hour=8),
            discovered_at=self.period_start.replace(hour=8),
            production_impact=RepairDetails.ProductionImpact.STOPPED,
            stopped_at=self.period_start.replace(hour=8),
            recovered_at=self.period_start.replace(hour=10),
        )
        self.create_failure(
            occurrence_status=RepairDetails.OccurrenceStatus.UNRECORDED,
            discovered_at=self.period_start.replace(hour=7),
            production_impact=RepairDetails.ProductionImpact.STOPPED,
            stopped_at=self.period_start.replace(hour=7),
            recovered_at=self.period_start.replace(hour=12),
        )

        report = self.query()

        self.assertEqual(
            [event.work_order_id for event in report.events],
            [earlier.pk, later.pk],
        )
        self.assertEqual(
            [event.downtime_duration for event in report.events],
            [timedelta(hours=2), timedelta(minutes=30)],
        )
        self.assertTrue(
            all(
                event.downtime_status == DowntimeDataStatus.COMPLETE
                for event in report.events
            )
        )
        self.assertEqual(report.total_unplanned_downtime, timedelta(hours=2.5))
        self.assertEqual(
            report.total_unplanned_downtime,
            sum(
                (
                    event.downtime_duration
                    for event in report.events
                    if event.downtime_status == DowntimeDataStatus.COMPLETE
                ),
                timedelta(0),
            ),
        )

    def test_not_stopped_is_distinct_from_missing_and_is_not_zero_filled(self):
        self.create_failure(
            occurred_at=self.period_start.replace(hour=8),
            discovered_at=self.period_start.replace(hour=8),
            production_impact=RepairDetails.ProductionImpact.NOT_STOPPED,
        )

        report = self.query()
        event = report.events[0]

        self.assertEqual(event.downtime_status, DowntimeDataStatus.NOT_STOPPED)
        self.assertIsNone(event.downtime_duration)
        self.assertEqual(report.missing_downtime_count, 0)
        self.assertIsInstance(report.events, tuple)
        with self.assertRaises(FrozenInstanceError):
            event.downtime_duration = timedelta(0)

    def test_missing_or_incomplete_production_impact_is_reported_without_zero_fill(
        self,
    ):
        attributed = self.create_failure(
            occurred_at=self.period_start.replace(hour=8),
            discovered_at=self.period_start.replace(hour=8),
            production_impact=RepairDetails.ProductionImpact.UNRECORDED,
        )
        unattributed = self.create_failure(with_details=False)

        report = self.query()

        self.assertEqual(
            [event.work_order_id for event in report.events],
            [attributed.pk],
        )
        self.assertEqual(
            report.events[0].downtime_status,
            DowntimeDataStatus.MISSING,
        )
        self.assertIsNone(report.events[0].downtime_duration)
        self.assertEqual(report.missing_downtime_count, 1)
        self.assertEqual(
            report.missing_downtime_count,
            sum(
                event.downtime_status == DowntimeDataStatus.MISSING
                for event in report.events
            ),
        )
        self.assertEqual(
            [event.work_order_id for event in report.unattributed_events],
            [unattributed.pk],
        )
        self.assertEqual(
            report.unattributed_events[0].downtime_status,
            DowntimeDataStatus.MISSING,
        )
        self.assertIsNone(report.unattributed_events[0].downtime_duration)
