from dataclasses import FrozenInstanceError
from uuid import uuid4

from django.test import TestCase

from apps.maintenance.asset_plan_readiness import read_plan_readiness
from apps.maintenance.asset_plan_triggers import TriggerChange, save_triggers
from apps.maintenance.tests.test_asset_plan_triggers import TriggerFixture


class ReadinessTests(TriggerFixture, TestCase):
    def report(self):
        return read_plan_readiness(self.asset.pk)

    def test_missing_asset(self):
        self.assert_error("asset_not_found", read_plan_readiness, uuid4())

    def test_no_draft(self):
        r = read_plan_readiness(self.make_asset("B").pk)
        self.assertEqual((r.state, r.draft_number, r.rows), ("draft_required", None, ()))
        self.assertEqual((r.review_number, r.config_number, r.exemption_number), (None,) * 3)
        self.assertEqual((r.maintenance_counts, r.operator_counts), (None, None))
        self.assertEqual((r.maintenance, r.operator), ("not_applicable",) * 2)

    def test_pending(self):
        r = self.report()
        self.assertEqual((r.maintenance_counts.pending, r.operator_counts.pending), (1, 1))
        self.assertEqual((r.catalog_id, r.round_no), (self.catalog_a.pk, self.version.review.round_no))
        self.assertEqual([(t.template_id, t.number, t.current_number) for t in r.templates], [(self.key, 1, 1)])
        self.assertEqual([(x.position, x.item.plan_item_id) for x in r.rows], [(1, self.m), (2, self.o)])
        self.assertEqual((r.scope, r.state), ("仅核对本阶段资料", "仍需补录"))
        with self.assertRaises(FrozenInstanceError):
            r.rows[0].position = 3

    def test_actual_origins_and_order_across_roles(self):
        self.expanded()
        self.applicable(self.m, self.month)
        self.applicable(self.o, expected=1)
        r = self.report()
        self.assertEqual(r.review_number, 2)
        self.assertEqual([x.item.plan_item_id for x in r.rows], [self.m, self.o, self.month, self.other])
        self.assertEqual([x.item.origin.number if x.item.origin else None for x in r.rows], [1, 2, 1, None])

    def test_no_prior_values(self):
        self.applicable(self.m)
        save_triggers(self.asset.pk, draft_number=1, expected_review_number=1, expected_number=0,
                      actor=self.actor, changes=(TriggerChange(self.m, "save", {"basis": "手册"}),),
                      change_reason="补录")
        self.save(self.both, expected_number=1)
        r = self.report()
        self.assertTrue(all(x.item.origin is None for x in r.rows))
        self.assertEqual((r.review_number, r.config_number), (0, 0))

    def test_new_selection(self):
        self.applicable(self.o)
        self.save(self.both, expected_number=1)
        r = self.report()
        self.assertEqual((r.draft_number, r.review_number, r.config_number, r.exemption_number), (2, 0, 0, 0))

    def test_renumbered(self):
        self.asset.asset_code = "B"
        self.asset.save()
        r = self.report()
        self.assertEqual((r.asset.id, r.asset.asset_code, r.draft_number), (self.asset.pk, "B", 1))
