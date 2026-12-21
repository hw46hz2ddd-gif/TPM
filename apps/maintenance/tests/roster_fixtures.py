from datetime import datetime, timedelta, timezone

from apps.maintenance.roster_input import Roster, ShiftRow
from apps.maintenance.tests.calendar_fixtures import jan


def at(n: int, hour: int) -> datetime:
    return datetime(2027, 1, n, hour, tzinfo=timezone(timedelta(hours=8)))


def r1() -> Roster:
    rows = (ShiftRow("A", at(9, 18), at(10, 2), jan(9), "样例乙第 4 条", number=21),
            ShiftRow("B", at(10, 2), at(10, 10), number=22))
    return Roster("R1", "2", "排班样例乙", "Asia/Shanghai", jan(8), jan(12), rows)
