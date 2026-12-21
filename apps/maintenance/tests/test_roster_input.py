from dataclasses import replace

from django.test import SimpleTestCase

from apps.maintenance.roster_input import prepare_roster
from apps.maintenance.tests.roster_fixtures import r1


class InputTests(SimpleTestCase):
    def setUp(self):
        self.base = r1()
        self.a, self.b = self.base.rows

    def prepare(self, **changes):
        return prepare_roster(replace(self.base, **changes))

    def test_positions_survive_bad_row_and_duplicate_numbers(self):
        rows = [self.a, {}, self.a]
        data = self.prepare(rows=rows)
        rows.clear()
        self.assertEqual([(x.position, x.number) for x in data.rows], [(1, 21), (2, None), (3, 21)])
        self.assertEqual([(i.position, i.field) for i in data.issues], [(2, "row")])
        self.assertIsNone(data.rows[1].raw)

    def test_header_and_row_errors_coexist(self):
        for number in (True, 0, -1):
            bad = self.prepare(start=self.a.start, rows=[replace(self.a, number=number, sheet=" ")])
            self.assertFalse(bad.header.valid or bad.header.range_valid)
            self.assertEqual({(i.position, i.field) for i in bad.issues},
                             {(None, "start"), (1, "number"), (1, "sheet")})
            self.assertTrue(all(i.reason and i.advice for i in bad.issues))

    def test_exact_text_and_safe_raw(self):
        data = self.prepare(version=" 02 ", rows=[replace(self.a, ref=" a01 ", evidence=" =原文 ", number=True)])
        row, = data.rows
        self.assertEqual((data.header.version, row.ref, row.raw.ref, row.evidence, row.number),
                         ("02", "a01", " a01 ", "=原文", None))
        mutable = []
        row, = self.prepare(rows=[replace(self.a, evidence=mutable, ref="A\0", day=self.a.start)]).rows
        self.assertIsNone(row.raw.evidence)
        self.assertEqual({i.field for i in row.issues}, {"ref", "day", "evidence"})

    def test_required_header_fields(self):
        for field in ("ref", "version", "zone", "source", "start", "end"):
            self.assertFalse(self.prepare(**{field: None}).header.valid)
        for zone in ("Factory", "posixrules", "localtime", "bad/zone"):
            self.assertFalse(self.prepare(zone=zone).header.valid)
        for source in (5, " ", "a\0"):
            self.assertFalse(self.prepare(source=source).header.valid)
        self.assertTrue(self.prepare(start=self.base.end).header.valid)
        self.assertFalse(self.prepare(start=self.base.end, end=self.base.start).header.range_valid)

    def test_shape_is_a_call_error(self):
        for value in (None, {}, replace(self.base, rows=set()), replace(self.base, rows=iter(()))):
            with self.assertRaises(TypeError):
                prepare_roster(value)

    def test_failed_offset_is_local_to_one_endpoint(self):
        from datetime import UTC, tzinfo

        from apps.maintenance.roster_match import match_shift
        from apps.maintenance.tests.test_roster_coverage import analyze

        a = self.a
        bad = replace(a, start=a.start.replace(tzinfo=tzinfo()))
        data = self.prepare(rows=[bad, self.b])
        broken, good = data.rows
        self.assertIsNone(broken.start)
        self.assertEqual(broken.end, a.end)
        self.assertEqual([(i.position, i.field) for i in data.issues], [(1, "start")])
        self.assertEqual(good.raw, self.b)
        found = match_shift(analyze(bad, self.b), "B", self.b.start.astimezone(UTC))
        self.assertEqual((found.day, found.facts[0].position), (self.b.start.date(), 2))

    def test_file_zone_can_be_copied_without_reopening_the_source(self):
        from dataclasses import asdict
        from io import BytesIO
        from struct import pack
        from zoneinfo import ZoneInfo

        # Synthetic TZif v1 with a single fixed +08:00 offset and no transitions.
        data = b"TZif" + bytes(16) + pack(">6I", 0, 0, 0, 0, 1, 4)
        data += pack(">iBB", 8 * 3600, 0, 0) + b"CST\0"
        with BytesIO(data) as stream:
            zone = ZoneInfo.from_file(stream, key="Asia/Shanghai")
        a = replace(self.a, start=self.a.start.replace(tzinfo=zone))
        result = self.prepare(rows=[a])
        snapshot = asdict(result)["rows"][0]["raw"]["start"]
        self.assertEqual(snapshot.isoformat(), a.start.isoformat())
        self.assertEqual(snapshot.tzname(), "Asia/Shanghai")
        self.assertFalse(result.issues)
