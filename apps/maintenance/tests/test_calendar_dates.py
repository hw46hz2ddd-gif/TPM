from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from apps.maintenance.calendar_coverage import summarize
from apps.maintenance.calendar_dates import locate, next_workday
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

    def test_local_fold_keeps_distinct_instant_evidence(self):
        day = date(2026, 11, 1)
        zone = ZoneInfo("America/New_York")
        days = calendar(start=day, end=day, zone=zone.key, rows=[DayRow(day, True, False)])
        first = datetime(2026, 11, 1, 1, 30, tzinfo=zone)
        earlier = locate(days, first)
        later = locate(days, first.replace(fold=1))
        self.assertEqual(earlier.original.isoformat(), "2026-11-01T01:30:00-04:00")
        self.assertEqual(later.local.isoformat(), "2026-11-01T01:30:00-05:00")
        self.assertNotEqual(earlier, later)
        self.assertEqual(len({earlier, later}), 2)
        self.assertEqual(locate(days, first), earlier)


class WorkdayTests(SimpleTestCase):
    def hint(self, days, n=8):
        first = locate(days, datetime(2027, 1, n, 8, tzinfo=UTC))
        return next_workday(days, first)

    def test_first_workday_only(self):
        one = self.hint(calendar())
        self.assertEqual((one.target.day, one.target.positions), (jan(9), (2,)))
        self.assertIsNone(self.hint(calendar(), 9))
        self.assertIsNone(self.hint(calendar(), 10))
        self.assertIsNone(self.hint(calendar(), 11))
        self.assertIsNone(self.hint(calendar(), 13))
        days = calendar(rows=[DayRow(jan(d), d >= 10, False) for d in (8, 9, 10, 11)])
        hint = self.hint(days)
        self.assertEqual(tuple(d.day for d in hint.rest), (jan(8), jan(9)))
        self.assertEqual(hint.target.day, jan(10))

    def test_stop_at_first_obstacle(self):
        day = DayRow(jan(9), True, False)
        for expected, middle in (("missing", []), ("conflict", [day, replace(day, work=False)]),
                                 ("insufficient", [replace(day, adjusted=True)]), ("duplicate", [day, day])):
            with self.subTest(expected=expected):
                rows = [DayRow(jan(8), False, False), *middle, DayRow(jan(10), True, False)]
                hint = self.hint(calendar(rows=rows))
                self.assertIsNone(hint.target)
                self.assertEqual((hint.blocked.state, hint.blocked.day), (expected, jan(9)))
                self.assertTrue(hint.reason)

    def test_end_of_coverage(self):
        outside = self.hint(calendar(end=jan(8)))
        self.assertIsNone(outside.target)
        self.assertEqual(outside.reason, "请补充后续覆盖")
        last = calendar(start=date.max, end=date.max, zone="UTC", rows=[DayRow(date.max, False, False)])
        first = locate(last, datetime.max.replace(tzinfo=UTC))
        maximum = next_workday(last, first)
        self.assertIsNone(maximum.target)
        self.assertEqual(maximum.reason, outside.reason)
