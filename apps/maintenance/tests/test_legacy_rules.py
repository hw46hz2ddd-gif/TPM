from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from apps.maintenance.legacy_rows import prepare_rows
from apps.maintenance.legacy_rules import assess_legacy, compare_parameters, draft_parameters
from apps.maintenance.readiness_results import ReadinessRow
from apps.maintenance.tests.test_legacy_rows import ROW
from apps.maintenance.tests.test_trigger_rules import FIRST, TIME


def legacy(cadence="Other", role="Maintenance", **parameters):
    raw = replace(ROW, cadence=cadence, responsible=role, parameters=parameters, period_text="按厂家要求")
    return assess_legacy(prepare_rows(uuid4(), (raw,))[0])


def fields(left, right):
    return tuple(d.field for d in compare_parameters(left, right))


class LegacyRuleTests(SimpleTestCase):
    def test_quarter(self):
        old = legacy(rule="calendar", frequency="quarterly")
        new = legacy("monthly", rule="calendar", **TIME)
        self.assertEqual((fields(old, new), old.missing), (("frequency",), ("first_due", "basis", "calendar")))

    def test_text_only(self):
        old = legacy()
        self.assertEqual((old.values, old.missing), ((), ("rule",)))
        no_rule = legacy(frequency="daily")
        self.assertEqual(no_rule.missing, ("rule",))
        self.assertFalse(no_rule.comparable)
        self.assertFalse(legacy(role="Unknown", rule="calendar").comparable)
        self.assertIn("cadence", legacy(None).missing)

    def test_unspecified_runtime(self):
        for group in ("daily", "weekly", "monthly"):
            implicit = legacy(group, **TIME)
            explicit = legacy(group, rule="calendar", **TIME)
            dual = legacy(group, rule="dual", **TIME)
            self.assertEqual((fields(implicit, dual), fields(explicit, dual)), ((), ("rule",)))
            self.assertEqual((implicit.missing, implicit.issues[0].code), (("rule",), "runtime_unknown"))
            self.assertNotIn("rule", implicit.explicit)
            self.assertEqual(dict(implicit.values)["frequency"], group)
            self.assertFalse(legacy(group, "Operator", **TIME).missing)

    def test_shift_and_condition(self):
        shift = legacy(rule="shift", shift="日", **TIME)
        self.assertEqual(shift.missing, ("shift_basis",))
        self.assertEqual(fields(shift, legacy(rule="shift", shift="夜")), ("shift",))
        condition = legacy(rule="condition", signal=" a ", source="X", condition="高", reset="低")
        self.assertFalse(condition.missing)
        self.assertEqual(fields(condition, legacy(rule="runtime", source="Y")), ("rule",))

    def test_manufacturer(self):
        for kind, key in (("calendar", "calendar"), ("shift", "shift"), ("condition", "signal")):
            old = legacy(rule="manufacturer", revision="1", underlying=kind, **{key: "旧"})
            new = legacy(rule="manufacturer", revision="2", underlying=kind, **{key: "新"})
            self.assertEqual(fields(old, new), tuple(sorted((key, "revision"))))
        old = legacy(rule="manufacturer", underlying="calendar", basis="A")
        new = legacy(rule="manufacturer", underlying="shift", basis="B")
        self.assertEqual(fields(old, new), ("underlying",))
        partial = legacy(rule="manufacturer", document="手册", basis="C")
        self.assertIn("underlying", partial.missing)
        self.assertNotIn("basis", partial.explicit)
        self.assertFalse(partial.issues)

    def test_units(self):
        hours = legacy(rule="runtime", unit="hours", baseline=0, threshold=1)
        for unit, expected in (({}, ()), ({"unit": "starts"}, ("unit",)), ({"unit": "hours"}, ("baseline", "threshold"))):
            self.assertEqual(fields(hours, legacy(rule="runtime", baseline=5, threshold=3, **unit)), expected)
        self.assertEqual(fields(hours, legacy(rule="dual", unit="hours", threshold=3)), ("rule", "threshold"))

    def test_zero(self):
        old = legacy(rule="runtime", baseline=0, threshold=Decimal("5.000000000000000001"), unit="hours")
        self.assertEqual(dict(old.values)["baseline"], Decimal("0"))
        self.assertEqual(fields(old, legacy(rule="runtime", unit="hours", threshold=5)), ("threshold",))

    def test_multiple_fields(self):
        old = legacy("daily", **TIME)
        new = legacy("daily", first_due=FIRST.replace(hour=9), basis="B", calendar="C2")
        self.assertEqual(fields(old, new), ("basis", "calendar", "first_due"))

    def test_ambiguous_clock(self):
        zone = ZoneInfo("America/New_York")
        early = datetime(2026, 11, 1, 1, 30, tzinfo=zone)
        gap = legacy("weekly", first_due=datetime(2026, 3, 8, 2, 30, tzinfo=zone))
        old = legacy("weekly", first_due=early)
        new = legacy("weekly", first_due=early.replace(fold=1))
        self.assertEqual((fields(old, new), gap.comparable), (("first_due",), False))
        diff, = compare_parameters(old, new)
        self.assertNotEqual(diff.before, diff.after)
        self.assertIsInstance(diff.before, tuple)

    def test_invalid_operator(self):
        for rule in ("runtime", "dual"):
            old = legacy(role="operator", rule=rule)
            self.assertEqual((old.comparable, old.issues[0].path), (False, "parameters.rule"))

    def test_invalid_keeps_valid_fields_and_gaps(self):
        for key, value in (("threshold", 0), ("threshold", object()), ("unexpected", "x")):
            old = legacy(rule="runtime", baseline=0, **{key: value})
            self.assertFalse(old.comparable)
            self.assertIn("unit", old.missing)
            self.assertEqual(dict(old.values)["baseline"], 0)
            self.assertIn("parameters." + key, [i.path for i in old.issues])
            self.assertFalse(fields(old, legacy(rule="calendar")))

    def test_reconfirm(self):
        row = ReadinessRow(1, None, "reconfirm_required", values=(("rule", "shift"),))
        self.assertFalse(fields(legacy(rule="calendar"), draft_parameters(row)))
        self.assertEqual(fields(legacy(rule="calendar"), draft_parameters(replace(row, state="partial"))), ("rule",))

    def test_unselected_branch_still_validates_known_fields(self):
        old = legacy(rule=" manufacturer ", document="手册", basis="待核")
        self.assertFalse(old.issues)
        for params in ({"threshold": -1}, {"typo": "abc"}, {"rule": "manufacturer", "frequency": "?"}):
            invalid = legacy(**params)
            self.assertFalse(invalid.comparable)
            self.assertTrue(invalid.issues)

    def test_missing_rule_does_not_invalidate_possible_dual_fields(self):
        old = legacy("monthly", unit="hours", threshold=20)
        self.assertEqual(old.missing, ("rule", "first_due", "basis", "calendar"))
        self.assertEqual(fields(old, legacy("weekly", rule="dual", unit="hours", threshold=40)), ("frequency",))

    def test_missing_branch_still_rejects_fractional_starts(self):
        for cadence in ("monthly", "other", None):
            for field in ("baseline", "threshold"):
                with self.subTest(cadence=cadence, field=field):
                    old = legacy(cadence, unit=" starts ", **{field: Decimal("1.5")})
                    self.assertIn("parameters." + field, [i.path for i in old.issues])
                    self.assertFalse(old.comparable)
                    self.assertFalse(fields(old, legacy("weekly", rule="dual")))

    def test_missing_identity_does_not_mask_invalid_values(self):
        for rule in ("runtime", "dual"):
            old = legacy(None, "Operator", rule=rule, threshold=-1)
            self.assertIn("cadence", old.missing)
            self.assertEqual({i.path for i in old.issues}, {"parameters.rule", "parameters.threshold"})
            self.assertFalse(old.comparable)
        old = legacy("Other", None, threshold=-1, signal="")
        self.assertEqual({i.path for i in old.issues}, {"parameters.signal", "parameters.threshold"})
        self.assertIn("responsible", old.missing)
        self.assertIn("rule", old.missing)
