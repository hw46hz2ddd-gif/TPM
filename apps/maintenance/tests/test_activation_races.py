from unittest import skipUnless

from django.db import connection, transaction
from django.test import TransactionTestCase

from apps.maintenance import asset_plan_simulation as simulation
from apps.maintenance.activation_consistency import consistent_gaps
from apps.maintenance.asset_plan_triggers import TriggerChange as C
from apps.maintenance.tests.simulation_fixtures import SHIFT, SimulationFixture
from apps.maintenance.tests.test_simulation_read_races import interleave


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrent commits")
class GapRaces(SimulationFixture, TransactionTestCase):
    mode = "standalone"

    def check_race(self, write, needle="maintenance_planreviewround"):
        def read():
            return consistent_gaps(self.asset.pk)

        before = read()
        if self.mode == "manual":
            connection.set_autocommit(False)
            try:
                during = interleave(read, write, needle)
                self.assertFalse(connection.get_autocommit())
            finally:
                connection.rollback()
                connection.set_autocommit(True)
        elif self.mode == "outer":
            with transaction.atomic():
                during = interleave(read, write, needle)
        else:
            during = interleave(read, write, needle)
        fresh = read()
        self.assertNotEqual(before, fresh)
        self.assertEqual(during, before if self.mode == "standalone" else fresh)

    def test_edit(self):
        self.ready()
        self.check_race(lambda: self.inspect_save(C(self.other_o, "save", dict(SHIFT, shift_basis="班末")),
                                                  number=1), "maintenance_inspectioncounter")

    def test_draft(self):
        self.check_race(lambda: self.save(self.choice, expected_number=1), "maintenance_assetplanversion")

    def test_submit(self):
        self.ready()
        pk = self.asset.pk
        expected = simulation.prepare_plan_review(pk).expected
        self.check_race(lambda: simulation.submit_plan_review(pk, actor=self.actor, expected=expected))

    def test_decision(self):
        self.ready()
        self.seed_round()
        pk = self.asset.pk
        key = simulation.prepare_plan_review(pk).latest_key
        self.check_race(lambda: simulation.decide_plan_review(pk, key=key, actor=self.peer, action="checked"))

    def test_removed_template(self):
        self.ready()
        self.seed_round("checked")
        self.save(self.extra, expected_number=2, expected_round=1)
        self.check_race(self.replace_template, "maintenance_templatereview")


class OuterGapRaces(GapRaces):
    mode = "outer"


class ManualGapRaces(GapRaces):
    mode = "manual"
