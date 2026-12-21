from dataclasses import replace
from io import BytesIO
from datetime import datetime, timedelta, timezone

from openpyxl import load_workbook

from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_triggers import TriggerChange
from apps.maintenance.catalog_versions import register_catalog
from apps.maintenance.models import AssetPlanVersion
from apps.maintenance.tests.simulation_fixtures import SimulationFixture, SHIFT
from apps.maintenance.tests.test_catalog_comparison import workbook_bytes
from apps.maintenance.tests.test_trigger_rules import TIME
from apps.maintenance.roster_input import Roster, ShiftRow
from apps.maintenance.tests.calendar_fixtures import jan


def at(n: int, hour: int) -> datetime:
    return datetime(2027, 1, n, hour, tzinfo=timezone(timedelta(hours=8)))


def r1() -> Roster:
    rows = (ShiftRow("A", at(9, 18), at(10, 2), jan(9), "样例乙第 4 条", number=21),
            ShiftRow("B", at(10, 2), at(10, 10), number=22))
    return Roster("R1", "2", "排班样例乙", "Asia/Shanghai", jan(8), jan(12), rows)


class MixedRosterFixture(SimulationFixture):
    def catalog(self, *rows):
        book = load_workbook(BytesIO(workbook_bytes([(k, v, "Operator") for k, v in rows])))
        for key in ("M02", "M03"):
            book["Checklist - Other"].append((key, "检查" + key, "Maintenance"))
        buffer = BytesIO()
        book.save(buffer)
        return register_catalog(buffer.getvalue(), filename="test.xlsx", source_ref="static", actor=self.actor)

    def mixed(self) -> None:
        ids = [self.catalog_a.items.get(task_id=x).pk for x in ("M02", "O-1", "M03")]
        items = tuple(replace(self.draft.items[k], catalog_item_id=n) for k, n in zip((0, 1, 0), ids, strict=True))
        extra = self.publish(replace(self.draft, items=items), *ids)
        self.save(self.both, extra, expected_number=1)
        self.version = AssetPlanVersion.objects.get(number=2)
        pks = tuple(self.version.items.order_by("position").values_list("pk", flat=True))
        self.m, self.o, self.per_shift, self.other_o, self.maker = pks
        judgments = [Judgment(pk, "excluded" if pk == self.o else "applicable", "核实") for pk in pks]
        self.review(*judgments, draft_number=2)
        shift = dict(SHIFT, first_due=at(10, 2))
        maker = dict(shift, rule="manufacturer", underlying="shift", document="D", model="X", revision="V", page="1")
        self.maintain(TriggerChange(self.m, "save", TIME), TriggerChange(self.per_shift, "save", shift),
                      TriggerChange(self.maker, "save", maker))
        self.inspect_save(TriggerChange(self.other_o, "save", shift))
