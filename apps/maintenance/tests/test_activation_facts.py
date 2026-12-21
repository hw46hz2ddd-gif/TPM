from django.test import TestCase

from apps.maintenance.asset_plan_readiness import _read_facts, read_plan_readiness
from apps.maintenance.asset_plan_triggers import TriggerChange as C
from apps.maintenance.models import ApplicabilityReview, AssetPlanVersion
from apps.maintenance.tests.simulation_fixtures import SimulationFixture
from apps.maintenance.tests.test_exemption_writes import ExemptionFixture


class FactsTests(SimulationFixture, TestCase):
    def test_clear_keeps_origin(self):
        self.applicable(self.m)
        before = _read_facts(self.asset.pk)
        self.maintain()
        self.maintain(C(self.m, "clear", {}), number=1)
        after = _read_facts(self.asset.pk)
        self.assertEqual((before.last, after.last[0].action, after.last[0].number), ((), "clear", 2))
        self.assertEqual(dict(after.report.rows[0].values)["frequency"], "weekly")
        self.assertEqual((after.plan_id, after.version_id), (self.version.plan_id, self.version.pk))
        self.assertEqual(after.report, read_plan_readiness(self.asset.pk))

    def test_latest_draft_only(self):
        empty = _read_facts(self.make_asset("B").pk)
        self.assertEqual((empty.version_id, empty.report.state), (None, "draft_required"))
        self.ready()
        self.assertEqual([c.plan_item_id for c in _read_facts(self.asset.pk).last], [self.m, self.other_o])
        self.save(self.choice, expected_number=2)
        new = _read_facts(self.asset.pk)
        self.assertEqual((new.report.draft_number, new.last), (3, ()))

    def test_shared_failure_hides_details(self):
        self.ready()
        other = self.make_asset("B")
        self.save(self.both, asset_id=other.pk)
        target = AssetPlanVersion.objects.get(plan__asset=other)
        ApplicabilityReview._writer.update(version=target)
        bad = _read_facts(self.asset.pk)
        self.assertEqual((bad.report.rows, bad.last, bad.exemption), ((), (), None))
        self.assertEqual(bad.report.problems[0].code, "review_inconsistent")


class ExemptionFactsTests(ExemptionFixture, TestCase):
    def test_reasserted_exclusion(self):
        self.write()
        self.review(self.exclude, expected_number=1)
        facts = _read_facts(self.asset.pk)
        self.assertIsNone(facts.exemption.current)
        self.assertEqual(facts.exemption.latest.reference, "X-17")
        self.assertEqual(facts.exemption.latest.excluded[0].plan_item_id, self.m)
