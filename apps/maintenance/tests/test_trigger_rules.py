from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from apps.maintenance import trigger_rules as rules
from apps.maintenance.checklist_catalog import ChecklistCadence

FIRST = datetime(2020, 1, 1, 8, tzinfo=ZoneInfo("Asia/Shanghai"))
TIME = dict(first_due=FIRST, basis="手册", calendar="C1")


class RuleTests(SimpleTestCase):
    def test_fixed_calendar(self):
        for cadence in (ChecklistCadence.DAILY, ChecklistCadence.WEEKLY, ChecklistCadence.MONTHLY):
            result = rules.assess(cadence, {})
            self.assertEqual(dict(result.values)["frequency"], cadence.value)
            self.assertCountEqual(result.missing, ("first_due", "basis", "calendar"))
            self.assertIn("calendar", result.external)
            for invalid in ({"rule": "runtime"}, {"frequency": "quarterly"}, {"threshold": 50}):
                with self.assertRaises(ValidationError):
                    rules.assess(cadence, invalid)
            self.assertFalse(rules.assess(cadence, TIME).missing)

    def test_other_rules(self):
        self.assertEqual(rules.assess("other", {}).missing, ("rule",))
        self.assertIn("frequency", rules.assess("other", dict(rule="calendar")).missing)
        for frequency in ("hourly", "daily", "weekly", "biweekly", "monthly", "bimonthly", "quarterly",
                          "semiannual", "annual"):
            result = rules.assess("other", dict(rule="calendar", frequency=frequency))
            self.assertCountEqual(result.missing, ("first_due", "basis", "calendar"))
            self.assertEqual(dict(result.values)["frequency"], frequency)
        for invalid in (dict(rule="x"), dict(frequency="daily"), dict(rule="calendar", frequency="week"),
                        dict(rule="calendar", calendar=" "), dict(rule="condition", signal="a\x00b"),
                        dict(rule="calendar", extra=False), dict(rule="calendar", first_due=datetime.now())):
            with self.assertRaises(ValidationError) as raised:
                rules.assess("other", invalid)
            self.assertIn("path", raised.exception.params)

    def test_shift_and_manufacturer(self):
        r = rules.assess("other", dict(rule="shift", **TIME))
        self.assertCountEqual(r.missing, ("shift", "shift_basis"))
        r = rules.assess("other", dict(rule="shift", shift="夜班", shift_basis="交班", **TIME))
        self.assertFalse(r.missing)
        self.assertCountEqual(r.external, ("calendar", "schedule", "overnight"))
        r = rules.assess("other", dict(rule="manufacturer", document="手册", underlying="calendar"))
        self.assertCountEqual(r.missing, ("model", "revision", "page", "frequency", "first_due", "basis", "calendar"))
        self.assertIn("document", r.external)
        self.assertIn("underlying", rules.assess("other", {"rule": "manufacturer"}).missing)

    def test_condition(self):
        condition = dict(signal=" 压差 ", source="X", condition="高", reset="复位")
        r = rules.assess("other", dict(rule="condition", **condition))
        self.assertFalse(r.missing)
        self.assertEqual(dict(r.values)["signal"], "压差")
        self.assertIn("signal", r.external)
        with self.assertRaises(ValidationError):
            rules.assess("other", dict(rule="condition", threshold=42))

    def test_runtime_and_dual(self):
        runtime = dict(unit="hours", threshold=Decimal("500.001"), baseline=0, sampled_at=FIRST, source="表计")
        r = rules.assess("monthly", dict(rule="dual", **runtime))
        self.assertCountEqual(r.missing, ("first_due", "basis", "calendar"))
        self.assertIn("mes_mapping", r.external)
        self.assertFalse(rules.assess("other", dict(rule="runtime", **runtime)).missing)
        self.assertIn("baseline", rules.assess("daily", {"rule": "dual"}).missing)
        for invalid in (dict(threshold=True), dict(unit="kg"), dict(threshold=0), dict(threshold=Decimal("NaN")),
                        dict(baseline=Decimal("Infinity")), dict(threshold=1.1), dict(baseline=-1),
                        dict(unit="starts", threshold=Decimal("1.5")), dict(sampled_at=datetime.now())):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                rules.assess("other", dict(rule="runtime", **invalid))

    def test_unit_change(self):
        old = dict(rule="runtime", threshold=Decimal("1.5"), unit="hours")
        with self.assertRaises(ValidationError):
            rules.validate_change("other", rules.TriggerChange(1, "save", old | {"unit": "starts"}), old,
                                  needs_confirmation=False)

    def test_aware_round_trip(self):
        old = dict(rule="dual", frequency="weekly", threshold=Decimal("2.00000000000000001"),
                   baseline=0, first_due=FIRST)
        encoded = rules.encode(old)
        restored = rules.decode(encoded)
        self.assertEqual(restored, old)
        self.assertEqual(restored["first_due"].tzinfo.key, "Asia/Shanghai")
        with self.assertRaises(ValidationError):
            rules.decode(encoded | {"first_due": "bad"})

    def test_explicit_removal(self):
        old = dict(rule="calendar", frequency="quarterly", basis="手册")
        keep = dict(rule="calendar", frequency="quarterly")
        def change(action, values, remove=(), stale=False):
            return rules.validate_change("other", rules.TriggerChange(1, action, values, remove), old,
                                         needs_confirmation=stale)
        for args in [("save", keep), ("save", old, ("basis",)), ("save", old),
                     ("save", old, (), True), ("reconfirm", old), ("clear", old), ("approve", {})]:
            with self.subTest(args=args), self.assertRaises(ValidationError):
                change(*args)
        self.assertIn("basis", change("reconfirm", keep, ("basis",), True).missing)
        self.assertEqual(dict(change("reconfirm", old, stale=True).values), old)
        self.assertFalse(change("clear", {}, stale=True).values)
        switched = change("save", dict(rule="condition"), ("basis", "frequency"))
        self.assertIn("signal", switched.missing)
        for cadence, values in (("other", {}), ("monthly", {"frequency": "monthly"})):
            with self.assertRaises(ValidationError):
                rules.validate_change(cadence, rules.TriggerChange(1, "save", values), {}, needs_confirmation=False)

    def test_decimal_scale_alone_is_not_a_change(self):
        old = dict(rule="runtime", threshold=Decimal("1.0"))
        with self.assertRaises(ValidationError):
            rules.validate_change("other", rules.TriggerChange(1, "save", old | {"threshold": 1}), old,
                                  needs_confirmation=False)

    def test_omission_cannot_disable_runtime(self):
        prior = dict(rule="dual", frequency="weekly")
        for action in ("save", "reconfirm"):
            with self.subTest(action=action), self.assertRaises(ValidationError):
                rules.validate_change("weekly", rules.TriggerChange(1, action, {"basis": "手册"}), prior,
                                      needs_confirmation=action == "reconfirm")
        calendar = rules.TriggerChange(1, "save", {"rule": "calendar", "basis": "手册"})
        self.assertNotIn("unit", rules.validate_change("weekly", calendar, prior, needs_confirmation=False).missing)
