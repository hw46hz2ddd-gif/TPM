from django.test import TestCase

from apps.maintenance.models import AssetPlanVersion, PlanReviewCounter, PlanReviewDecision, PlanReviewRound
from apps.maintenance.simulation_chain import assert_editable, checked_snapshot, next_number, read_chain
from apps.maintenance.tests.simulation_fixtures import SimulationFixture


class ChainTests(SimulationFixture, TestCase):
    def test_no_history(self):
        chain = assert_editable(self.asset.pk, 0)
        self.assertEqual((chain.head, chain.pending, chain.problem), (0, None, ""))
        for n in (False, "0", 0.0, -1, 2**31):
            self.assertEqual(self.error_code(assert_editable, self.asset.pk, n), "invalid_number")

    def test_missing_tail(self):
        self.ready()
        self.seed_round("returned")
        row = self.seed_round(number=2)
        self.assertEqual(read_chain(self.asset.pk).pending, row)
        PlanReviewRound._writer.filter(pk=row.pk).delete()
        self.assertEqual(read_chain(self.asset.pk).missing_ranges, ((2, 2),))
        self.assertEqual(self.error_code(assert_editable, self.asset.pk, 1), "simulation_inconsistent")
        PlanReviewCounter._writer.update(number=2**31-1)
        self.assertEqual(read_chain(self.asset.pk).missing_ranges, ((2, 2**31-1),))

    def test_wrong_owner(self):
        self.ready()
        self.seed_round("checked")
        other = self.make_asset("B")
        self.save(self.both, asset_id=other.pk)
        version = AssetPlanVersion.objects.get(plan__asset=other)
        PlanReviewRound._writer.update(version=version)
        for pk in (self.asset.pk, other.pk):
            self.assertEqual(self.error_code(assert_editable, pk, 1), "simulation_inconsistent")

    def test_decision_claims_and_counter(self):
        self.ready()
        self.seed_round("returned")
        other = self.make_asset("B")
        self.assertEqual(assert_editable(self.asset.pk, 1).head, 1)
        PlanReviewDecision._writer.update(asset_uuid=other.pk)
        for asset in (self.asset, other):
            self.assertTrue(read_chain(asset.pk).problem)
        PlanReviewDecision._writer.update(asset_uuid=self.asset.pk)
        PlanReviewRound._writer.update(state="pending")
        self.assertTrue(read_chain(self.asset.pk).problem)
        PlanReviewRound._writer.update(state="returned")
        PlanReviewCounter._writer.all().delete()
        self.assertTrue(read_chain(self.asset.pk).problem)

    def test_bad_payload_still_locked(self):
        self.ready()
        row = self.seed_round()
        self.assertEqual(checked_snapshot(row).header.version_id, self.version.pk)
        PlanReviewRound._writer.update(payload={})
        self.assertEqual(self.error_code(checked_snapshot, read_chain(self.asset.pk).pending),
                         "simulation_snapshot_invalid")
        self.assertEqual(self.error_code(assert_editable, self.asset.pk, 0), "simulation_locked")

    def test_limit(self):
        self.assertEqual(next_number(0), 1)
        self.assertEqual(self.error_code(next_number, 2**31-1), "simulation_exhausted")
