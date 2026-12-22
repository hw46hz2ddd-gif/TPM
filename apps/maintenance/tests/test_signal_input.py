from dataclasses import asdict, replace
from importlib.util import find_spec

from django.test import SimpleTestCase


class SignalInputTests(SimpleTestCase):
    def setUp(self):
        self.assertIsNotNone(find_spec("apps.maintenance.signal_input"), "Candidate signal preparation is missing")
        from .. import signal_input
        from .signal_fixtures import sig01

        self.api = signal_input
        self.assertTrue(hasattr(signal_input, "prepare_signals"), "Candidate preparation entry point is missing")
        self.candidate = sig01()

    def test_envelope(self):
        prepare = self.api.prepare_signals
        for invalid in (None, {}, [self.candidate]):
            with self.subTest(candidate=type(invalid)), self.assertRaises(TypeError):
                prepare(invalid)
        for invalid in (None, {}, "rows", iter(())):
            with self.subTest(rows=type(invalid)), self.assertRaises(TypeError):
                prepare(replace(self.candidate, rows=invalid))
        missing_records = replace(self.candidate)
        del missing_records.rows
        with self.assertRaises(TypeError):
            prepare(missing_records)
        missing_version = replace(self.candidate)
        del missing_version.version
        result = prepare(missing_version)
        self.assertFalse(result.header.valid)
        self.assertEqual(dict(result.header.raw)["version"], None)
        self.assertEqual(tuple(issue.field for issue in result.header.issues), ("version",))

        for container in ([], ()):
            with self.subTest(container=type(container)):
                result = prepare(replace(self.candidate, rows=container, ref=" SIG-01 "))
                self.assertEqual(result.rows, ())
                self.assertTrue(result.header.valid)
                self.assertEqual(result.header.issues, ())
                self.assertEqual((result.header.ref, result.header.version, result.header.source),
                                 ("SIG-01", "2", "设备工程部合成资料"))
                self.assertEqual(dict(result.header.raw),
                                 {"ref": " SIG-01 ", "version": "2", "source": "设备工程部合成资料"})

        for field in ("ref", "version", "source"):
            for value in (None, "", "  \t", "a\x00b", 2):
                with self.subTest(field=field, value=value):
                    result = prepare(replace(self.candidate, **{field: value}))
                    self.assertFalse(result.header.valid)
                    self.assertIsNone(getattr(result.header, field))
                    self.assertEqual(dict(result.header.raw)[field], value)
                    issue, = result.header.issues
                    self.assertEqual((issue.position, issue.field), (None, field))
                    self.assertTrue(issue.reason and issue.advice)
                    self.assertEqual(tuple(row.number for row in result.rows), (18, 19, 20, 21, 22, 23, 24))
                    self.assertEqual(tuple(row.valid for row in result.rows),
                                     (True, True, True, True, True, True, False))

    def test_bad_row_keeps_all_fields(self):
        prepare = self.api.prepare_signals
        baseline = self.candidate.rows[0]
        abnormalities = {
            "asset_code": 31, "signal": " ", "source": "T\x001", "condition": None, "reset": "",
            "reference": 3.5, "sheet": "\t", "number": True, "note": "a\x00b",
        }
        formula = '=HYPERLINK("https://example.invalid/t1")'
        link = "https://example.invalid/original"
        valid = replace(baseline, reference=link, note=formula, condition=formula)
        result = prepare(replace(self.candidate, rows=(
            {"signal": "轴承温度"}, replace(baseline, **abnormalities), valid, baseline,
        )))
        malformed, bad, good, repeated = result.rows
        self.assertEqual(tuple(row.position for row in result.rows), (1, 2, 3, 4))
        self.assertFalse(malformed.valid)
        self.assertFalse(malformed.located)
        self.assertEqual(dict(malformed.raw)["row"].type_name, "dict")
        issue, = malformed.issues
        self.assertEqual((issue.position, issue.field), (1, "row"))
        self.assertTrue(len(bad.issues) == 9 and not bad.valid and good.valid)
        self.assertFalse(bad.located)
        self.assertEqual(tuple(issue.field for issue in bad.issues), tuple(abnormalities))
        for field, value in abnormalities.items():
            self.assertEqual(dict(bad.raw)[field], value)
            self.assertIsNone(getattr(bad, field))
        for issue in bad.issues:
            self.assertEqual(issue.position, 2)
            self.assertTrue(issue.reason and issue.advice)
        self.assertEqual(bad.task_id, "M02")
        self.assertEqual((good.number, repeated.number), (18, 18))
        self.assertEqual((good.reference, good.note, good.condition), (link, formula, formula))
        self.assertEqual((dict(good.raw)["reference"], dict(good.raw)["note"]), (link, formula))
        missing_signal = replace(baseline)
        del missing_signal.signal
        row, = prepare(replace(self.candidate, rows=[missing_signal])).rows
        self.assertFalse(row.valid or row.located)
        self.assertIsNone(dict(row.raw)["signal"])
        self.assertEqual(tuple(issue.field for issue in row.issues), ("signal",))

        for value in (0, -1, True, False, "18"):
            with self.subTest(number=value):
                row, = prepare(replace(self.candidate, rows=[replace(baseline, number=value)])).rows
                self.assertTrue(row.valid and row.located)
                self.assertIsNone(row.number)
                self.assertEqual(dict(row.raw)["number"], value)
                issue, = row.issues
                self.assertEqual((issue.position, issue.field, issue.code), (1, "number", "invalid_number"))

    def test_separate_identity_rules(self):
        baseline = self.candidate.rows[0]
        omitted = self.candidate.rows[3]
        rows = [
            replace(baseline, asset_code=" Straße ", task_id=" STRASSE "),
            replace(baseline, asset_code="sTRASSE", task_id="Straße"),
            replace(baseline, asset_code=" B "),
            omitted,
            replace(baseline, task_id=None),
            replace(baseline, task_id="  "),
            replace(baseline, task_id=2),
            replace(baseline, task_id="M\x0002"),
        ]
        a, b, other, *optional = self.api.prepare_signals(replace(self.candidate, rows=rows)).rows
        states = tuple(row.owner_state for row in optional)
        self.assertTrue(a.asset_key == b.asset_key and a.owner_key == b.owner_key
                        and states == ("omitted", "omitted", "invalid", "invalid", "invalid"))
        self.assertEqual((a.asset_code, a.task_id, a.asset_key, a.owner_key, other.asset_key),
                         ("Straße", "STRASSE", "strasse", "strasse", "b"))
        self.assertEqual((dict(a.raw)["asset_code"], dict(a.raw)["task_id"]), (" Straße ", " STRASSE "))
        self.assertEqual((dict(b.raw)["asset_code"], dict(b.raw)["task_id"]), ("sTRASSE", "Straße"))
        self.assertEqual(tuple(dict(row.raw)["task_id"] for row in optional), (None, None, "  ", 2, "M\x0002"))
        self.assertTrue(all(row.owner_key is None and row.valid and row.located for row in optional))
        self.assertEqual(tuple(tuple(issue.field for issue in row.issues) for row in optional),
                         ((), (), ("task_id",), ("task_id",), ("task_id",)))

    def test_literal_fields(self):
        clean = self.api.clean
        baseline = self.candidate.rows[0]
        texts = ("T1", "T 1", "t1", "Ｔ１", "T01", "bearing temperature", "轴承温度", "温度≥80℃",
                 "温度>=80℃", "温度≥80°C", "温度 >= 80°C", "持续5分钟", "持续300秒")
        for field in ("signal", "source", "condition", "reset"):
            with self.subTest(field=field):
                sample = [replace(baseline, **{field: " \t" + value + "\n"}) for value in texts]
                result = self.api.prepare_signals(replace(self.candidate, rows=sample))
                self.assertEqual(tuple(getattr(row, field) for row in result.rows), texts)
                self.assertEqual(tuple(dict(row.raw)[field] for row in result.rows),
                                 tuple(" \t" + value + "\n" for value in texts))
                self.assertTrue(all(row.valid and row.issues == () for row in result.rows))
        sources = {clean(value) for value in (" T1 ", " t1 ", " T01 ")}
        self.assertTrue(clean(" T1 ") == "T1" and len(sources) == 3
                        and clean("温度≥80℃") != clean("温度 >= 80°C")
                        and clean("持续5分钟") != clean("持续300秒"))

    def test_alias_and_hostile_value(self):
        calls = []

        def refuse(*args):
            calls.append("custom method")
            raise AssertionError("Candidate values must not run arbitrary methods")

        class HostileType(type):
            __getattribute__ = refuse
            __eq__ = refuse

        class Hostile(metaclass=HostileType):
            __str__ = __repr__ = __bool__ = __deepcopy__ = __iter__ = __getattribute__ = refuse

        baseline = replace(self.candidate.rows[0], note=Hostile())
        original = [baseline, baseline]
        candidate = replace(self.candidate, rows=original)
        result = self.api.prepare_signals(candidate)
        baseline.signal = "已修改"
        candidate.ref = "已修改"
        original.clear()
        copied = asdict(result)
        positions = tuple(row["position"] for row in copied["rows"])
        names = tuple(row["signal"] for row in copied["rows"])
        self.assertTrue(positions == (1, 2) and calls == [] and names == ("轴承温度", "轴承温度"))
        self.assertEqual(copied["header"]["ref"], "SIG-01")
        for row, position in zip(result.rows, (1, 2)):
            self.assertTrue(row.valid)
            self.assertIsNone(row.note)
            self.assertEqual(dict(row.raw)["note"].type_name, "Hostile")
            issue, = row.issues
            self.assertEqual((issue.position, issue.field), (position, "note"))
