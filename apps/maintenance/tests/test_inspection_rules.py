from datetime import datetime
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from apps.maintenance.checklist_catalog import ChecklistCadence as Cadence
from apps.maintenance.inspection_rules import assess_inspection, validate_inspection
from apps.maintenance.tests.test_trigger_rules import TIME
from apps.maintenance.trigger_rules import TriggerChange, decode, encode


class InspectionRuleTests(SimpleTestCase):
    def test_fixed(self):
        for cadence in (Cadence.DAILY, Cadence.WEEKLY, Cadence.MONTHLY):
            result = assess_inspection(cadence, {})
            self.assertEqual(dict(result.values), {"rule": "calendar", "frequency": cadence.value})
            self.assertEqual(result.missing, ("first_due", "basis", "calendar"))
            for data in ({"frequency": "quarterly"}, {"rule": "shift"}, {"rule": "dual"}, {"rule": "runtime"}):
                self.assertRaises(ValidationError, assess_inspection, cadence, data)
            self.assertRaises(ValidationError, validate_inspection, cadence,
                              TriggerChange(1, "save", dict(result.values)), {}, needs_confirmation=False)

    def test_other_empty(self):
        self.assertEqual(assess_inspection(Cadence.OTHER, {}).missing, ("rule",))
        for frequency in ("hourly", "daily", "weekly", "biweekly", "monthly", "bimonthly",
                          "quarterly", "semiannual", "annual"):
            params = dict(TIME, rule="calendar", frequency=frequency)
            result = assess_inspection(Cadence.OTHER, params)
            self.assertEqual((result.missing, result.external), ((), ("calendar",)))

    def test_shift(self):
        result = assess_inspection(Cadence.OTHER, dict(TIME, rule="shift", shift="A"))
        self.assertEqual((result.missing, result.external), (("shift_basis",), ("calendar", "schedule", "overnight")))

    def test_condition(self):
        data = dict(rule="condition", signal="温度", source="表", condition="超限", reset="复位")
        result = assess_inspection(Cadence.OTHER, data)
        self.assertEqual((result.missing, result.external), ((), ("signal",)))

    def test_manufacturer(self):
        result = assess_inspection(Cadence.OTHER, {"rule": "manufacturer"})
        self.assertEqual(result.missing, ("model", "document", "revision", "page", "underlying"))
        source = dict(rule="manufacturer", model="A", document="B", revision="1", page="3")
        for branch, expected in (("calendar", ("calendar",)), ("shift", ("calendar", "schedule", "overnight")),
                                 ("condition", ("signal",))):
            result = assess_inspection(Cadence.OTHER, dict(source, underlying=branch))
            self.assertEqual(result.external, ("document", *expected))
            self.assertTrue(result.missing)

    def test_forbid_dual(self):
        for rule in ("runtime", "dual"):
            change = TriggerChange(1, "save", {"rule": rule})
            self.assertRaises(ValidationError, assess_inspection, Cadence.OTHER, change.values)
            self.assertRaises(ValidationError, validate_inspection, Cadence.OTHER, change, {}, needs_confirmation=False)

    def test_invalid_fields(self):
        for data in ({"rule": " "}, {"rule": "calendar", "unit": "hours"}, {"rule": "calendar", "x": "1"},
                     {"rule": "condition", "calendar": "C"}, {"rule": "manufacturer", "underlying": "manufacturer"},
                     {"rule": "manufacturer", "underlying": "runtime"}, {"rule": "shift", "basis": "  "}):
            self.assertRaises(ValidationError, assess_inspection, Cadence.OTHER, data)

    def test_actions(self):
        previous = {"rule": "shift", "shift": "A"}
        for action, data in (("save", previous), ("save", {"rule": "calendar"}), ("other", previous)):
            self.assertRaises(ValidationError, validate_inspection, Cadence.OTHER,
                              TriggerChange(1, action, data), previous, needs_confirmation=False)
        result = validate_inspection(Cadence.OTHER, TriggerChange(1, "save", {"rule": "calendar"}, ("shift",)),
                                     previous, needs_confirmation=False)
        self.assertIn("frequency", result.missing)

    def test_fold(self):
        zone = ZoneInfo("America/New_York")
        early, late = [dict(first_due=datetime(2026, 11, 1, 1, 30, tzinfo=zone, fold=f)) for f in (0, 1)]
        self.assertNotEqual(encode(early), encode(late))
        for data in early, late:
            value = assess_inspection(Cadence.DAILY, data)
            self.assertEqual(decode(encode(dict(value.values)))["first_due"].fold, data["first_due"].fold)

    def test_gap(self):
        gap = dict(first_due=datetime(2026, 3, 8, 2, 30, tzinfo=ZoneInfo("America/New_York")))
        self.assertRaises(ValidationError, assess_inspection, Cadence.DAILY, gap)
