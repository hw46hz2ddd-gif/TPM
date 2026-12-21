from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from apps.maintenance.calendar_coverage import summarize
from apps.maintenance.calendar_dates import locate
from apps.maintenance.calendar_input import DayRow, prepare
from apps.maintenance.tests.calendar_fixtures import jan, sample


def calendar(**changes):
    return summarize(prepare(replace(sample(), **changes)))


class DateTests(SimpleTestCase):
    def test_both_directions_and_midnight(self):
        first = datetime(2027, 1, 8, 18, tzinfo=UTC)
        east = locate(calendar(), first)
        self.assertEqual(east.original, first)
        self.assertEqual(east.local.isoformat(), "2027-01-09T02:00:00+08:00")
        self.assertEqual(east.day_delta, 1)
        west = locate(calendar(zone="UTC"), east.local)
        self.assertEqual((west.day.day, west.day_delta), (jan(8), -1))
        self.assertEqual(west.original.tzinfo.key, "Asia/Shanghai")
        midnight = locate(calendar(), first.replace(hour=16))
        self.assertEqual(midnight.day.day, jan(9))
        self.assertEqual(locate(calendar(), first.replace(hour=16) - timedelta(microseconds=1)).day.day, jan(8))

    def test_fold(self):
        day = date(2026, 11, 1)
        days = calendar(start=day, end=day, zone="America/New_York", rows=[DayRow(day, True, False)])
        repeated = [locate(days, datetime(2026, 11, 1, hour, 30, tzinfo=UTC)) for hour in (5, 6)]
        self.assertEqual([p.local.strftime("%H:%M %z") for p in repeated], ["01:30 -0400", "01:30 -0500"])
        for item in repeated:
            self.assertEqual(item.local.timestamp(), item.original.timestamp())

    def test_no_invented_date(self):
        first = datetime(2027, 1, 8, 8, tzinfo=ZoneInfo("Asia/Shanghai"))
        edges = [locate(calendar(), first.replace(day=d)) for d in (7, 8, 12, 13)]
        self.assertEqual([p.day.state for p in edges], ["outside", "usable", "usable", "outside"])
        for days, stamp in ((calendar(), first.replace(tzinfo=None)), (calendar(), None),
                            (calendar(zone=""), first), (calendar(version=" "), first),
                            (calendar(), datetime.max.replace(tzinfo=UTC))):
            with self.subTest(stamp=stamp, header=days.data.header):
                result = locate(days, stamp)
                self.assertEqual(result.original, stamp)
                self.assertTrue(result.local is None and result.day is None and result.reason)
