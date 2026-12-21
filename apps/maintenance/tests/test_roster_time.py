from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from apps.maintenance.roster_input import ShiftRow, prepare_roster
from apps.maintenance.roster_time import locate_due, resolve_times
from apps.maintenance.tests.roster_fixtures import at, jan, r1


def times(**kwargs):
    return resolve_times(prepare_roster(replace(r1(), **kwargs)))


class TimeTests(SimpleTestCase):
    def test_fold_is_one_elapsed_hour(self):
        ny = datetime(2027, 11, 7, 1, 30, tzinfo=ZoneInfo("America/New_York"))
        data = times(start=ny.date(), end=ny.date(), zone=ny.tzinfo.key, rows=[ShiftRow("A", ny, ny.replace(fold=1))])
        shift, = data.rows
        self.assertEqual((shift.start.isoformat(), shift.end.isoformat()),
                         ("2027-11-07T05:30:00+00:00", "2027-11-07T06:30:00+00:00"))
        self.assertEqual((shift.day, shift.basis), (ny.date(), "起止同日"))
        self.assertEqual(data.bounds.end - data.bounds.start, timedelta(hours=25))

    def test_bad_endpoints_do_not_create_a_shift(self):
        spring = ShiftRow("A", datetime.fromisoformat("2027-03-14T02:30-05:00"),
                          datetime.fromisoformat("2027-03-14T04:00-04:00"))
        invalid, = times(zone="America/New_York", rows=[spring]).rows
        self.assertIsNone(invalid.start)
        self.assertIsNotNone(invalid.end)
        _, b = r1().rows
        bad = (datetime.fromisoformat("2027-01-10T02:00+09:00"), b.start.replace(tzinfo=None), b.end, at(10, 11))
        rows = times(rows=[replace(b, start=t) for t in bad]).rows
        self.assertTrue(all(x.state == "invalid" and x.issues for x in (*rows, invalid)))
        self.assertEqual([x.start is None for x in rows], [True, True, False, False])

    def test_right_midnight_is_only_a_valid_end(self):
        end = at(13, 0)
        exact = ShiftRow("A", at(12, 20), end, jan(12), "排班记录")
        data = times(rows=[exact, replace(exact, end=end + timedelta(microseconds=1)), replace(exact, start=at(7, 23))])
        self.assertEqual([x.state for x in data.rows], ["inside", "outside", "outside"])
        due = locate_due(data.data.header, end)
        self.assertEqual((due.blockers, due.local.date()), (("outside",), jan(13)))

    def test_unreliable_boundaries(self):
        for zone, day in (("Pacific/Apia", date(2011, 12, 30)), ("America/Havana", date(2020, 11, 1)),
                          ("UTC", date.max)):
            data = times(zone=zone, start=day, end=day, rows=[])
            self.assertIsNone(data.bounds)
            self.assertTrue(any(str(day) in i.reason for i in data.issues))

    def test_due_preserves_zone_and_direction(self):
        header = prepare_roster(r1()).header
        ny = datetime(2027, 11, 7, 1, 30, tzinfo=ZoneInfo("America/New_York"))
        first, second = (locate_due(header, ny.replace(fold=n)) for n in (0, 1))
        self.assertEqual(first.original_zone, "America/New_York")
        self.assertNotEqual(first.instant, second.instant)
        self.assertNotEqual(first.original_iso, second.original_iso)
        t = datetime(2027, 1, 9, 18, tzinfo=UTC)
        self.assertEqual(locate_due(header, t).day_delta, 1)
        self.assertEqual(locate_due(replace(header, zone="America/New_York"), t.replace(hour=1)).day_delta, -1)
        overflow = locate_due(header, datetime.max.replace(tzinfo=UTC))
        self.assertEqual((overflow.blockers, overflow.local), (("conversion_failed",), None))

    def test_attribution_requires_its_own_evidence(self):
        a, b = r1().rows
        rows = [a, replace(a, day=jan(10)), replace(a, end=at(11, 2), day=jan(10)),
                replace(a, evidence=None), replace(a, day=None), replace(a, day=None, evidence=None),
                replace(a, day=jan(8)), replace(a, end=at(10, 0), evidence=None), b, replace(b, day=jan(9))]
        cases = times(rows=rows).rows
        self.assertEqual([x.day for x in cases], [jan(9), jan(10), jan(10), None, None, None, None, None, jan(10), None])
        self.assertEqual([i.field for i in cases[3].issues], ["evidence"])
        self.assertEqual({i.field for i in cases[5].issues}, {"day", "evidence"})
        self.assertEqual(cases[6].row.raw.day, jan(8))
        self.assertEqual(cases[8].basis, "起止同日")
