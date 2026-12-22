"""Synthetic candidates for the joint preflight example in design section 7."""

from ..calendar_input import Candidate, DayRow
from ..document_input import DocumentList, DocumentRow
from ..roster_input import Roster, ShiftRow
from ..signal_input import SignalList, SignalRow
from .calendar_fixtures import jan
from .roster_fixtures import at


def candidates() -> dict[str, object]:
    zone = "Asia/Shanghai"
    return {
        "calendar": Candidate("CAL-2027", "V3", "人事部门", zone, jan(9), jan(12), [
            DayRow(jan(n), n != 10, False, sheet="工厂日历", number=index)
            for index, n in enumerate((9, 10, 11, 12, 12), 2)
        ]),
        "roster": Roster("ROSTER-01", "V5", "生产部门", zone, jan(10), jan(11), [
            ShiftRow("B", at(10, 0), at(10, 6), sheet="班表", number=2),
            ShiftRow("C", at(10, 6), at(10, 14), sheet="班表", number=3),
            ShiftRow("D", at(10, 14), at(10, 22), sheet="班表", number=4),
            ShiftRow("A", at(10, 22), at(11, 6), jan(10), "夜班按开班日归属", "班表", 5),
            ShiftRow("C", at(11, 6), at(11, 14), sheet="班表", number=6),
            ShiftRow("D", at(11, 14), at(11, 22), sheet="班表", number=7),
            ShiftRow("B", at(11, 22), at(12, 0), jan(11), "夜班按开班日归属", "班表", 8),
        ]),
        "documents": DocumentList("DOC-01", "V2", "设备工程部", [
            DocumentRow("D", "V3", "12", "complete", ["Y"], "本页仅适用于 Y", "甲公司",
                        source_ref="厂家原页", sheet="机型清单", number=2),
        ]),
        "signals": SignalList("SIG-01", "V7", "自动化部门", [
            SignalRow("A", "轴承温度", "T1", "高温报警", "人工复位", task_id="M02",
                      reference="信号原表", sheet="测点清单", number=2),
        ]),
    }
