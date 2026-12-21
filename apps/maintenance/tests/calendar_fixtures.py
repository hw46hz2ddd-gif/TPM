from datetime import date, datetime

from apps.maintenance.asset_plan_triggers import TriggerChange
from apps.maintenance.calendar_input import Candidate, DayRow
from apps.maintenance.tests.simulation_fixtures import P100Fixture, SHIFT
from apps.maintenance.tests.test_trigger_rules import TIME


def jan(n: int) -> date:
    return date(2027, 1, n)


def sample() -> Candidate:
    rows = (
        DayRow(jan(8), False, True, "通知甲第 1 条", number=8),
        DayRow(jan(9), True, True, "通知甲第 1 条", number=9),
        DayRow(jan(11), True, False, number=10),
        DayRow(jan(11), False, False, number=11),
        DayRow(jan(12), True, False, number=12),
    )
    return Candidate("C1", "3", "样例通知甲", "Asia/Shanghai", jan(8), jan(12), rows)


class CalendarFixture(P100Fixture):
    def calendar_p100(self) -> None:
        self.checked_p100()
        t1 = datetime.fromisoformat("2027-01-08T08:00:00+08:00")
        t2 = datetime.fromisoformat("2027-01-09T18:00:00+00:00")
        maintenance = dict(TIME, basis="维护1", first_due=t1)
        inspection = dict(SHIFT, basis="点检3", shift_basis="班末", first_due=t2)
        self.maintain(TriggerChange(self.m, "save", maintenance), number=2, review=5, expected_round=2)
        self.inspect_save(TriggerChange(self.o, "save", inspection), number=5, review=5, expected_round=2)
