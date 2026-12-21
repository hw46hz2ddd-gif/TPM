from dataclasses import replace
from datetime import UTC, datetime

from django.test import TestCase

from apps.maintenance.activation_items import item_gaps
from apps.maintenance.asset_plan_activation_gaps import read_plan_activation_gaps
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_triggers import TriggerChange
from apps.maintenance.inspection_rules import assess_inspection
from apps.maintenance.models import ApplicabilityItem
from apps.maintenance.roster_input import prepare_roster
from apps.maintenance.roster_items import select_shifts
from apps.maintenance.tests.roster_fixtures import MixedRosterFixture, at, r1
from apps.maintenance.tests.simulation_fixtures import SimulationFixture
from apps.maintenance.trigger_rules import assess


class SelectionTests(MixedRosterFixture, TestCase):
    def test_select_each_current_item_once(self):
        self.mixed()
        current = read_plan_activation_gaps(self.asset.pk).current
        with self.assertNumQueries(0):
            items = select_shifts(current, prepare_roster(r1()).header).items
        self.assertEqual([(x.schedule.position, x.schedule.task_id, x.ref) for x in items],
                         [(3, "M02", "A"), (4, "O-1", "A"), (5, "M03", "A")])
        self.assertTrue(all(x.overnight.item_id == x.calendar.item_id == x.schedule.item_id for x in items))
        self.assertEqual(current.counts, (0, 11, 4))
        self.assertEqual([g.code for g in current.gaps if g.task_id == "M03"],
                         ["document", "calendar", "schedule", "overnight"])

    def test_rules(self):
        self.mixed()
        current = read_plan_activation_gaps(self.asset.pk).current
        m, o = current.rows[2:4]

        def select(row, values):
            rule = (assess if row is m else assess_inspection)("other", values)
            changed = replace(row, values=rule.values, missing=rule.missing, external=rule.external)
            return select_shifts(replace(current, gaps=item_gaps(changed, None)), prepare_roster(r1()).header)

        for rule in ("calendar", "dual", "condition", "runtime", "manufacturer"):
            self.assertFalse(select(m, {"rule": rule}).items)
        for branch in ("condition", "calendar"):
            self.assertFalse(select(o, dict(rule="manufacturer", underlying=branch)).items)
        nested, = select(o, dict(rule="manufacturer", underlying="shift")).items
        self.assertEqual((nested.schedule.role, nested.schedule.rule), ("operator", "manufacturer"))
        self.assertEqual(select(m, {"rule": "manufacturer"}).state, "unselected")


class ScopeTests(SimulationFixture, TestCase):
    def selected(self, pk=None, **header):
        current = read_plan_activation_gaps(pk or self.asset.pk).current
        with self.assertNumQueries(0):
            return select_shifts(current, prepare_roster(replace(r1(), **header)).header)

    def test_independent_blockers(self):
        self.add_other()
        self.applicable(self.other_o)
        self.inspect_save(TriggerChange(self.other_o, "save", {"rule": "shift"}))
        self.applicable(self.other_o, expected=1)
        blocked, = self.selected(source="").items
        self.assertEqual(set(blocked.blockers), {"reconfirm", "invalid_header", "missing_ref", "missing_due"})

    def test_missing_calendar_or_basis_does_not_block(self):
        self.add_other()
        self.applicable(self.other_o)
        self.inspect_save(TriggerChange(self.other_o, "save", dict(rule="shift", first_due=at(10, 2), shift="A")))
        item, = self.selected().items
        self.assertEqual((item.ref, item.shift_basis, item.calendar_ref, item.blockers), ("A", None, None, ()))
        self.assertIn("按 R1 第 2 版试核", item.notice)

    def test_blocked_notice(self):
        self.ready()
        outside, = self.selected().items
        self.assertIn("outside", outside.blockers)
        self.assertIn("计划未指定班表版本", outside.notice)
        self.assertNotIn("试核", outside.notice)
        current = read_plan_activation_gaps(self.asset.pk).current
        base = next(g for g in current.gaps if g.code == "schedule")
        values = dict(base.values, first_due=datetime.max.replace(tzinfo=UTC))
        gap = replace(base, values=tuple(values.items()))
        overflow, = select_shifts(replace(current, gaps=(gap,)), prepare_roster(r1()).header).items
        self.assertIn("conversion_failed", overflow.blockers)

    def test_scope_is_not_inferred_from_an_empty_list(self):
        self.assertEqual(self.selected(self.make_asset("B").pk).state, "no_draft")
        self.assertEqual(self.selected().state, "pending")
        self.review(Judgment(self.m, "excluded", "无"), Judgment(self.o, "excluded", "无"))
        self.exempt()
        self.assertEqual(self.selected().state, "none")

    def test_rule_missing(self):
        self.add_other()
        self.review(Judgment(self.m, "excluded", "无"), Judgment(self.o, "excluded", "无"),
                    Judgment(self.other_o, "applicable", "待选"), draft_number=2)
        self.assertEqual(self.selected().state, "unselected")

    def test_replacement(self):
        self.ready()
        self.replace_template()
        self.assertEqual((self.selected().state, self.selected().items), ("reselect", ()))

    def test_review_unverifiable(self):
        self.ready()
        ApplicabilityItem._writer.filter(plan_item_id=self.m).update(note="")
        self.assertEqual((self.selected().state, self.selected().items), ("unknown", ()))
