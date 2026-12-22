from dataclasses import replace
from io import BytesIO

from openpyxl import load_workbook

from apps.maintenance.asset_plan_triggers import TriggerChange
from apps.maintenance.catalog_versions import register_catalog
from apps.maintenance.models import AssetPlanVersion
from apps.maintenance.tests.simulation_fixtures import SimulationFixture
from apps.maintenance.tests.test_catalog_comparison import workbook_bytes


class SignalPlanFixture(SimulationFixture):
    def catalog(self, *rows):
        book = load_workbook(BytesIO(workbook_bytes([(k, v, "Operator") for k, v in rows])))
        for task, role in (("M02", "Maintenance"), ("O01", "Operator"),
                           ("O02", "Operator"), ("M03", "Maintenance")):
            book["Checklist - Other"].append((task, "观察" + task, role))
        stream = BytesIO()
        book.save(stream)
        return register_catalog(stream.getvalue(), filename="signals.xlsx", source_ref="test", actor=self.actor)

    def signal_draft(self, *, configure: bool = True) -> None:
        ids = [self.catalog_a.items.get(task_id=k).pk for k in ("M02", "O01", "O02", "M03")]
        items = tuple(replace(self.draft.items[i], catalog_item_id=pk)
                      for i, pk in zip((0, 1, 1, 0), ids, strict=True))
        self.signal_choice = self.publish(replace(self.draft, items=items), *ids)
        self.key = self.signal_choice.template_id
        self.save(self.signal_choice, expected_number=1)
        self.version = AssetPlanVersion.objects.get(number=2)
        self.m02, self.o01, self.o02, self.m03 = self.version.items.order_by("position").values_list("pk", flat=True)
        if not configure:
            return
        self.applicable(self.m02, self.o01, self.o02, self.m03)
        self.maintain(
            TriggerChange(self.m02, "save", dict(rule="condition", signal="轴承温度", source="T1",
                                                 condition="高温报警", reset="人工复位")),
            TriggerChange(self.m03, "save", dict(rule="manufacturer", underlying="condition", model="示例",
                                                 document="D", revision="V", page="1", signal="振动", source="T3",
                                                 condition="振动报警", reset="人工复位")),
        )
        self.inspect_save(
            TriggerChange(self.o01, "save", dict(rule="condition", signal="轴承温度", source="T1",
                                                 condition="高温预警", reset="自动复位")),
            TriggerChange(self.o02, "save", dict(rule="condition", signal="油压", source="T2",
                                                 condition="低压报警", reset="自动复位")),
        )
