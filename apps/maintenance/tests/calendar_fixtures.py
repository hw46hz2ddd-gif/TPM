from datetime import date

from apps.maintenance.calendar_input import Candidate, DayRow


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
