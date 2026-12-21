from unittest import skipUnless

from django.db import connection, transaction
from django.test import TransactionTestCase

from apps.maintenance.asset_plan_calendar import preflight_plan_calendar
from apps.maintenance.asset_plan_triggers import TriggerChange
from apps.maintenance.tests.calendar_fixtures import jan, sample
from apps.maintenance.tests.simulation_fixtures import SHIFT, SimulationFixture
from apps.maintenance.tests.test_simulation_read_races import interleave


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrent calendar preflight")
class CalendarRaces(SimulationFixture, TransactionTestCase):
    mode = "standalone"

    def check_views(self, write, needle):
        candidate = sample()

        def read():
            return preflight_plan_calendar(self.asset.pk, candidate=candidate)

        def observe():
            with connection.cursor() as cursor:
                cursor.execute("SHOW transaction_isolation")
                return connection.get_autocommit(), cursor.fetchone()[0]

        def check_mode():
            mode = observe()
            during = interleave(read, write, needle)
            self.assertEqual(observe(), mode)
            return during

        before = read()
        if self.mode == "manual":
            connection.set_autocommit(False)
            try:
                during = check_mode()
            finally:
                connection.rollback()
                connection.set_autocommit(True)
        elif self.mode == "outer":
            with transaction.atomic():
                during = check_mode()
        else:
            during = check_mode()
        fresh = read()
        self.assertNotEqual(before, fresh)
        self.assertEqual(during, before if self.mode == "standalone" else fresh)
        return fresh

    def test_transaction_views(self):
        self.ready()
        first = SHIFT["first_due"].replace(year=2027, month=1, day=9)
        change = TriggerChange(self.other_o, "save", dict(SHIFT, first_due=first))
        fresh = self.check_views(lambda: self.inspect_save(change, number=1), "maintenance_inspectioncounter")
        self.assertEqual(fresh.lines[-1].first.day.day, jan(9))

    def test_new_draft(self):
        fresh = self.check_views(lambda: self.save(self.choice, expected_number=1), "maintenance_assetplanversion")
        self.assertEqual(fresh.current.header.draft_number, 2)

    def test_current_template_changes(self):
        self.ready()
        fresh = self.check_views(self.replace_template, "maintenance_templatereview")
        self.assertEqual((fresh.current.state, fresh.lines), ("须重选", ()))


class OuterCalendarRaces(CalendarRaces):
    mode = "outer"


class ManualCalendarRaces(CalendarRaces):
    mode = "manual"
