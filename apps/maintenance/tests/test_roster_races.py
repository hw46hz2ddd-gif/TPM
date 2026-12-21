from unittest import skipUnless
from unittest.mock import patch

from django.db import connection, transaction
from django.test import TransactionTestCase

from apps.maintenance import asset_plan_roster
from apps.maintenance.asset_plan_activation_gaps import read_plan_activation_gaps
from apps.maintenance.asset_plan_simulation import prepare_plan_review, submit_plan_review
from apps.maintenance.asset_plan_triggers import TriggerChange
from apps.maintenance.tests.calendar_fixtures import jan, sample
from apps.maintenance.tests.roster_fixtures import at, r1
from apps.maintenance.tests.simulation_fixtures import SHIFT, SimulationFixture
from apps.maintenance.tests.test_simulation_read_races import interleave


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrent roster preflight")
class RosterRaces(SimulationFixture, TransactionTestCase):
    mode = "standalone"

    def check_views(self, write, needle):
        def read():
            # Submission alone changes the simulation but may leave the projected lines identical.
            captured = []

            def capture(pk):
                gaps = read_plan_activation_gaps(pk)
                captured.append(gaps)
                return gaps

            with patch.object(asset_plan_roster, "read_plan_activation_gaps", capture):
                report = asset_plan_roster.preflight_plan_roster(self.asset.pk, roster=r1(), calendar=sample())
            gaps, = captured
            self.assertEqual(report.current, gaps.current)
            return gaps, report

        def observe():
            with connection.cursor() as cursor:
                cursor.execute("SHOW transaction_isolation")
                return connection.get_autocommit(), cursor.fetchone()[0]

        def during_write():
            original = observe()
            pair = interleave(read, write, needle)
            self.assertEqual(observe(), original)
            return pair

        before = read()
        if self.mode == "manual":
            connection.set_autocommit(False)
            try:
                during = during_write()
            finally:
                connection.rollback()
                connection.set_autocommit(True)
        elif self.mode == "outer":
            with transaction.atomic():
                during = during_write()
        else:
            during = during_write()
        fresh = read()
        self.assertNotEqual(before, fresh)
        self.assertEqual(during, before if self.mode == "standalone" else fresh)
        return before, fresh

    def test_draft(self):
        _, fresh = self.check_views(lambda: self.save(self.choice, expected_number=1), "maintenance_assetplanversion")
        self.assertEqual(fresh[1].current.header.draft_number, 2)

    def test_configuration(self):
        self.ready()
        change = TriggerChange(self.other_o, "save", dict(SHIFT, first_due=at(10, 2)))
        before, fresh = self.check_views(lambda: self.inspect_save(change, number=1), "maintenance_inspectioncounter")
        self.assertIn("outside", before[1].lines[0].item.blockers)
        match = fresh[1].lines[0].match
        self.assertEqual((match.facts[0].relation, match.day), ("end", jan(9)))

    def test_template(self):
        self.ready()
        _, fresh = self.check_views(self.replace_template, "maintenance_templatereview")
        self.assertEqual((fresh[1].current.state, fresh[1].lines), ("须重选", ()))

    def test_submission(self):
        self.ready()
        pk = self.asset.pk
        expected = prepare_plan_review(pk).expected
        before, fresh = self.check_views(lambda: submit_plan_review(pk, actor=self.actor, expected=expected),
                                         "maintenance_planreviewround")
        self.assertEqual((before[0].simulation.state, fresh[0].simulation.state), ("未模拟送审", "待审"))
        self.assertEqual(before[1], fresh[1])


class OuterRosterRaces(RosterRaces):
    mode = "outer"


class ManualRosterRaces(RosterRaces):
    mode = "manual"
