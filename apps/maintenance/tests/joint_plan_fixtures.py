"""Synthetic second draft for the five-item example in design section 7."""

from dataclasses import replace
from io import BytesIO

from openpyxl import load_workbook

from ..asset_plan_triggers import TriggerChange
from ..catalog_versions import register_catalog
from ..models import AssetPlanVersion
from .roster_fixtures import at
from .simulation_fixtures import SimulationFixture
from .test_catalog_comparison import workbook_bytes


CALENDAR = dict(first_due=at(9, 10), basis="手册", calendar="CAL-2027")
SHIFT = dict(CALENDAR, rule="shift", first_due=at(11, 2), shift="A", shift_basis="交接前")
SIGNAL = dict(rule="condition", signal="轴承温度", source="T1", condition="高温报警", reset="人工复位")
DOCUMENT = dict(rule="manufacturer", model="X", document="D", revision="V3", page="12")
RUNTIME = dict(rule="runtime", unit="hours", threshold=500, baseline=0, sampled_at=at(9, 10), source="表计")


class JointPlanFixture(SimulationFixture):
    def catalog(self, *rows):
        book = load_workbook(BytesIO(workbook_bytes([(k, v, "Operator") for k, v in rows])))
        book["Checklist - Weekly"].append(("M01", "周检", "Maintenance"))
        for task in ("M02", "M03", "M04"):
            book["Checklist - Other"].append((task, "核查" + task, "Maintenance"))
        book["Checklist - Other"].append(("O01", "班前观察", "Operator"))
        stream = BytesIO()
        book.save(stream)
        return register_catalog(stream.getvalue(), filename="joint.xlsx", source_ref="test", actor=self.actor)

    def joint_draft(self, *tasks: str) -> tuple[int, ...]:
        self.asset.model = "X"
        self.asset.manufacturer = "甲公司"
        self.asset.save()
        ids = tuple(self.catalog_a.items.get(task_id=task).pk for task in tasks)
        items = tuple(replace(self.draft.items[1 if task == "O01" else 0], catalog_item_id=pk)
                      for task, pk in zip(tasks, ids, strict=True))
        self.joint_choice = self.publish(replace(self.draft, items=items), *ids)
        self.key = self.joint_choice.template_id
        self.save(self.joint_choice, expected_number=1)
        self.version = AssetPlanVersion.objects.get(plan__asset=self.asset, number=2)
        return tuple(self.version.items.order_by("position").values_list("pk", flat=True))

    def device_a(self) -> None:
        ids = self.joint_draft("M01", "M02", "M03", "M04", "O01")
        self.m01, self.m02, self.m03, self.m04, self.o01 = ids
        self.applicable(*ids)
        self.maintain(
            TriggerChange(self.m01, "save", CALENDAR),
            TriggerChange(self.m02, "save", SIGNAL),
            TriggerChange(self.m03, "save", dict(SHIFT, **DOCUMENT, underlying="shift")),
            TriggerChange(self.m04, "save", RUNTIME),
        )
        self.inspect_save(TriggerChange(self.o01, "save", SHIFT))
