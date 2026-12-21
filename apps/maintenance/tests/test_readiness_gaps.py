from django.test import TestCase

from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_readiness import read_plan_readiness
from apps.maintenance.asset_plan_triggers import TriggerChange
from apps.maintenance.tests.test_trigger_rules import FIRST, TIME
from apps.maintenance.tests.test_trigger_writes import WriteFixture


class GapTests(WriteFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.expanded()
        self.quarter = dict(rule="calendar", frequency="quarterly")
        self.dual = dict(rule="dual", unit="hours", threshold=500, source="表", sampled_at=FIRST, **TIME)

    def report(self):
        return read_plan_readiness(self.asset.pk)

    def test_mixed_pending(self):
        self.applicable(self.m)
        self.write(TriggerChange(self.m, "save", TIME))
        r = self.report()
        self.assertEqual(r.pending_ids, (self.o, self.month, self.other))
        self.assertEqual(r.incomplete_ids, r.pending_ids)
        self.assertEqual(r.configuration_ids, ())
        self.assertEqual(r.external, ((self.m, "calendar"),))

    def test_quarterly(self):
        self.applicable(self.other)
        self.write(TriggerChange(self.other, "save", self.quarter))
        row = self.report().rows[-1]
        self.assertEqual((row.last_number, row.state), (1, "partial"))
        self.assertEqual(row.missing, ("first_due", "basis", "calendar"))

    def test_filled_then_clear(self):
        self.applicable(self.other)
        self.write(TriggerChange(self.other, "save", self.quarter | TIME))
        self.assertEqual(self.report().rows[-1].state, "filled")
        self.write(TriggerChange(self.other, "clear", {}), number=1)
        row = self.report().rows[-1]
        self.assertEqual((row.state, row.missing, row.external), ("empty", ("rule",), ()))
        self.assertEqual((row.last_number, row.values), (2, ()))

    def test_dual(self):
        self.applicable(self.month)
        self.write(TriggerChange(self.month, "save", self.dual))
        row = self.report().rows[2]
        self.assertEqual((dict(row.values)["frequency"], row.missing), ("monthly", ("baseline",)))

    def test_dual_checks(self):
        self.applicable(self.month)
        self.write(TriggerChange(self.month, "save", self.dual))
        row = self.report().rows[2]
        self.assertEqual(row.external, ("calendar", "mes_mapping", "freshness", "counter_reset"))

    def test_per_row(self):
        self.applicable(self.m, self.month)
        self.write(*(TriggerChange(pk, "save", TIME) for pk in (self.m, self.month)))
        r = self.report()
        self.assertEqual([i for i, k in r.external if k == "calendar"], [self.m, self.month])

    def test_zero_baseline(self):
        self.applicable(self.month)
        self.write(TriggerChange(self.month, "save", dict(self.dual, baseline=0)))
        row = self.report().rows[2]
        self.assertNotIn("baseline", row.missing)
        self.assertEqual((dict(row.values)["baseline"], row.state), (0, "filled"))

    def test_both_calendar_lists(self):
        self.applicable(self.m)
        r = self.report()
        self.assertIn("calendar", r.rows[0].missing)
        self.assertIn((self.m, "calendar"), r.external)
        self.assertEqual(dict(r.rows[0].values)["frequency"], "weekly")

    def test_resubmitted_partial(self):
        self.applicable(self.m, self.month)
        self.write(TriggerChange(self.m, "save", {"basis": "手册"}), TriggerChange(self.month, "save", TIME))
        self.applicable(self.m, expected=1)
        self.applicable(self.o, self.other, expected=2)
        r = self.report()
        row = r.rows[0]
        self.assertEqual((row.state, r.incomplete_ids.count(self.m)), ("reconfirm_required", 1))
        self.assertEqual(row.missing, ("first_due", "calendar"))
        self.assertEqual((r.reconfirm_ids, r.configuration_ids), ((self.m,), (self.m, self.other)))
        self.assertEqual(r.rows[2].state, "filled")
        self.assertEqual(dict(r.rows[1].values)["frequency"], "daily")
        self.assertIn("first_due", r.rows[1].missing)
        self.write(TriggerChange(self.m, "reconfirm", TIME), expected=3, number=1)
        self.assertEqual(self.report().incomplete_ids, (self.o, self.other))

    def test_excluded_hides_old_configuration(self):
        self.applicable(self.m)
        self.write(TriggerChange(self.m, "save", TIME))
        self.review(Judgment(self.m, "excluded", "拆除"), draft_number=2, expected_number=1)
        row = self.report().rows[0]
        self.assertEqual((row.item.note, row.values, row.last_number, row.external), ("拆除", (), None, ()))
