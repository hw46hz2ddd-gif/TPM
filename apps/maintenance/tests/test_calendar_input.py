from dataclasses import replace
from datetime import datetime

from django.test import SimpleTestCase

from apps.maintenance.calendar_input import DayRow, prepare
from apps.maintenance.tests.calendar_fixtures import jan, sample


class InputTests(SimpleTestCase):
    def test_preserve_positions_and_source(self):
        original = sample()
        prepared = prepare(replace(original, version="03", ref=" C1 "))
        self.assertEqual([(r.position, r.number) for r in prepared.rows], list(enumerate(range(8, 13), 1)))
        self.assertEqual((prepared.header.version, prepared.header.ref), ("03", "C1"))
        self.assertEqual(prepared.header.raw.ref, " C1 ")
        self.assertEqual(prepared.rows[0].raw, original.rows[0])
        self.assertEqual(prepared.issues, ())

    def test_bad_header(self):
        for field, value in (("ref", " "), ("version", 1), ("source", "x\x00y"),
                             ("zone", "Mars/Base"), ("zone", "../UTC"), ("zone", None)):
            with self.subTest(field=field):
                bad = prepare(replace(sample(), **{field: value}))
                self.assertFalse(bad.header.valid)
                self.assertTrue(bad.header.range_valid)
                self.assertEqual([(i.position, i.field) for i in bad.issues], [(None, field)])
                self.assertTrue(bad.issues[0].advice and bad.issues[0].reason)
        for start in (jan(13), None, datetime(2027, 1, 1)):
            self.assertFalse(prepare(replace(sample(), start=start)).header.range_valid)
        for value in ({}, replace(sample(), rows={})):
            with self.assertRaises(TypeError):
                prepare(value)

    def test_opaque_source_and_single_day(self):
        rows = [DayRow(jan(8), True, False, number=5)] * 2
        single = prepare(replace(sample(), source="=1+1", end=jan(8), rows=rows))
        self.assertTrue(single.header.valid)
        self.assertEqual(single.header.source, "=1+1")
        rows.clear()
        self.assertEqual([r.position for r in single.rows], [1, 2])

    def test_strict_row_types(self):
        rows = [DayRow(datetime(2027, 1, 8), 1, 0, number=True), DayRow(jan(9), True, False), {}]
        report = prepare(replace(sample(), rows=rows))
        bad, good, last = report.rows
        self.assertEqual({i.field for i in bad.issues}, {"day", "work", "adjusted", "number"})
        self.assertIsNone(bad.day)
        self.assertIsNone(bad.work)
        self.assertEqual((good.work, good.adjusted, good.issues), (True, False, ()))
        self.assertEqual([(i.position, i.field) for i in last.issues], [(3, "row")])
        self.assertIsNone(last.raw)

    def test_adjustment_requires_evidence(self):
        rows = [DayRow(jan(8), False, True), DayRow(jan(9), True, True, "  "),
                DayRow(jan(8), False, False), DayRow(jan(9), True, False)]
        report = prepare(replace(sample(), rows=rows))
        self.assertEqual([(i.position, i.field) for i in report.issues], [(1, "evidence"), (2, "evidence")])
        self.assertTrue(report.header.valid)
        self.assertEqual([r.issues for r in report.rows[2:]], [(), ()])

    def test_optional_values_never_keep_mutable_objects(self):
        record = DayRow(jan(10), None, None, {}, "a\x00b", -1)
        row, = prepare(replace(sample(), rows=[record])).rows
        self.assertEqual({i.field for i in row.issues}, {"work", "adjusted", "evidence", "sheet", "number"})
        self.assertIsNone(row.raw.evidence)

    def test_placeholder_and_system_zones_cannot_establish_a_factory_day(self):
        for key in ("Factory", "posixrules", "localtime", "right/UTC", "posix/UTC"):
            with self.subTest(key=key):
                report = prepare(replace(sample(), zone=key))
                self.assertFalse(report.header.valid)
                self.assertEqual([(i.field, i.code) for i in report.issues], [("zone", "invalid_zone")])
        for key in ("UTC", "Asia/Shanghai", "America/New_York"):
            self.assertTrue(prepare(replace(sample(), zone=key)).header.valid)
