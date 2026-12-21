from dataclasses import replace

from django.test import TestCase

from apps.maintenance.activation_items import item_gaps
from apps.maintenance.asset_plan_activation_gaps import read_plan_activation_gaps
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_triggers import TriggerChange
from apps.maintenance.calendar_input import prepare
from apps.maintenance.calendar_items import select_items
from apps.maintenance.inspection_rules import assess_inspection
from apps.maintenance.models import ApplicabilityItem, InspectionCounter
from apps.maintenance.tests.calendar_fixtures import sample
from apps.maintenance.tests.simulation_fixtures import SimulationFixture
from apps.maintenance.tests.test_trigger_rules import FIRST, TIME
from apps.maintenance.trigger_rules import assess


class CalendarItemTests(SimulationFixture, TestCase):
    def current(self):
        return read_plan_activation_gaps(self.asset.pk).current

    def selected(self, current, **changes):
        with self.assertNumQueries(0):
            return select_items(current, prepare(replace(sample(), **changes)))

    def test_reference_identity(self):
        self.ready()
        current = self.current()
        base = current.gaps[0]
        for ref in (" C1 ", "C01", "c1", "C2", "C1 第 3 版", ""):
            with self.subTest(ref=ref):
                gap = replace(base, values=tuple(dict(TIME, calendar=ref).items()))
                item, = self.selected(replace(current, gaps=(gap,)))
                if ref == " C1 ":
                    self.assertEqual(item.blockers, ())
                    self.assertEqual(item.notice, "按 C1 第 3 版试核，计划未指定版本")
                    self.assertEqual(item.first_due, FIRST)
                else:
                    self.assertIn("ref_mismatch" if ref else "missing_ref", item.blockers)
        empty, = self.selected(replace(current, gaps=(replace(base, values=()),)))
        self.assertEqual(set(empty.blockers), {"missing_ref", "missing_due"})
        for header in ({"source": ""}, {"zone": ""}, {"version": None}):
            self.assertTrue(all("invalid_header" in i.blockers for i in self.selected(current, **header)))

    def test_rules(self):
        self.ready()
        current = self.current()
        m, _, o = current.rows
        self.assertEqual([i.gap.item_id for i in self.selected(current)], [self.m, self.other_o])

        def evaluate(row, parameters):
            assessor = assess if row is m else assess_inspection
            rule = assessor("other", parameters)
            updated = replace(row, values=rule.values, missing=rule.missing, external=rule.external)
            return self.selected(replace(current, gaps=item_gaps(updated, None)))

        calendar = dict(TIME, rule="calendar", frequency="hourly")
        manufacturer = dict(TIME, rule="manufacturer", revision="C2")
        for row, values, expected in (
            (m, calendar, True), (m, dict(calendar, rule="dual"), True),
            (m, dict(manufacturer, underlying="calendar", frequency="daily"), True),
            (m, dict(manufacturer, underlying="shift"), False), (m, dict(TIME, rule="shift"), False),
            (o, dict(TIME, rule="shift"), False), (o, calendar, False),
            (o, dict(manufacturer, underlying="calendar", frequency="monthly"), False),
        ):
            with self.subTest(rule=values, expected=expected):
                item, = evaluate(row, values)
                self.assertEqual(item.blockers, ())
                self.assertIs(item.maintenance_calendar, expected)
        for rule in ({}, {"rule": "runtime"}, {"rule": "condition"}, {"rule": "manufacturer"}):
            self.assertEqual(evaluate(m, rule), ())

    def test_reconfirmation_and_exclusion(self):
        self.assertEqual(self.selected(self.current()), ())
        self.applicable(self.m)
        self.maintain()
        self.review(Judgment(self.m, "applicable", "新依据"), expected_number=1)
        changed, = self.selected(self.current())
        self.assertIn("reconfirm", changed.blockers)
        self.review(Judgment(self.m, "excluded", "不适用"), expected_number=2)
        self.assertEqual(self.selected(self.current()), ())

    def test_stale_or_partial(self):
        self.ready()
        InspectionCounter._writer.update(number=4)
        self.assertEqual([i.gap.item_id for i in self.selected(self.current())], [self.m])
        self.replace_template()
        stale = self.current()
        self.assertTrue(stale.reference)
        self.assertEqual(self.selected(stale), ())
        ApplicabilityItem._writer.filter(plan_item_id=self.m).update(note="")
        self.assertEqual(self.selected(self.current()), ())

    def test_blocked_items_identify_candidate_without_claiming_trial(self):
        self.applicable(self.m)
        self.maintain(TriggerChange(self.m, "save", {"calendar": "C1", "basis": "手册"}))
        missing, = self.selected(self.current())
        self.maintain(number=1)
        self.review(Judgment(self.m, "applicable", "新依据"), expected_number=1)
        outdated, = self.selected(self.current())
        for item, reason in ((missing, "missing_due"), (outdated, "reconfirm")):
            with self.subTest(reason=reason):
                self.assertIn(reason, item.blockers)
                self.assertIn("C1 第 3 版", item.notice)
                self.assertIn("计划未指定版本", item.notice)
                self.assertNotIn("试核", item.notice)
