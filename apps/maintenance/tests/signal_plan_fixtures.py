from dataclasses import replace
from io import BytesIO

from openpyxl import load_workbook

from apps.maintenance.asset_plan_triggers import TriggerChange
from apps.maintenance.catalog_versions import register_catalog
from apps.maintenance.models import AssetPlanVersion
from apps.maintenance.tests.simulation_fixtures import SimulationFixture
from apps.maintenance.tests.test_catalog_comparison import workbook_bytes


def legacy_signal_payload():
    """Synthetic format 1 snapshot packed by the archived 6cc20b4 producer."""
    return {
        "header": {
            "asset": {"id": "ee3ccdae-7d8d-475d-b26f-565466dbcafe", "asset_code": "A", "name": "测试机"},
            "plan_id": 1,
            "version_id": 2,
            "draft_number": 2,
            "created_by_id": 1,
            "created_at": "2026-12-22T07:26:47.635697+00:00",
            "reason": "现场核对",
            "item_count": 1,
            "catalog_id": "9c5ac75f-5587-49ed-876a-0d20201df4d6",
            "approval_id": 1,
            "round_no": 1,
            "review_id": 1,
            "review_number": 1,
            "config_id": 1,
            "config_number": 1,
            "inspection_id": None,
            "inspection_number": 0,
            "exemption_id": None,
            "exemption_number": 0,
            "maintenance_counts": {"pending": 0, "applicable": 1, "excluded": 0},
            "operator_counts": {"pending": 0, "applicable": 0, "excluded": 0},
        },
        "rows": [
            {
                "position": 1,
                "plan_item_id": 3,
                "template_item_id": 3,
                "task_key": "m02",
                "source": {
                    "template_index": 0,
                    "template_id": "120e2c63-da70-43c8-a561-ed17fd60ac87",
                    "number": 1,
                    "name": "例行检查",
                    "source_ref": "手册",
                    "source_version": "V1",
                    "position": 1,
                    "source": {
                        "id": 5,
                        "version": {
                            "id": "9c5ac75f-5587-49ed-876a-0d20201df4d6",
                            "identity": {
                                "sha256": "7c48f789e5d7bc195d9d357e4cf4aa0835d92f404313fde4a164feecd525cf19",
                                "parser_version": "checklist-catalog-v1",
                            },
                        },
                        "item": {
                            "sheet_name": "Checklist - Other",
                            "source_row_number": 3,
                            "cadence": "other",
                            "task_id": "M02",
                            "description_cn": "核查M02",
                            "responsible": "maintenance",
                        },
                    },
                    "acceptance": "复核结果",
                    "steps": [
                        {
                            "action": "读数",
                            "standard": "参照刻线",
                            "pass_criteria": "在标示区间内",
                            "result_requirement": "记录读数和单位",
                        },
                        {
                            "action": "查看窗口",
                            "standard": "示例图",
                            "pass_criteria": "没有渗漏",
                            "result_requirement": "记录有无渗漏",
                        },
                    ],
                    "selection_index": 0,
                },
                "judgment": {
                    "id": 1,
                    "status": "applicable",
                    "note": "手册",
                    "origin_id": 1,
                    "origin": {
                        "number": 1,
                        "actor_id": 1,
                        "created_at": "2026-12-22T07:26:47.641785+00:00",
                        "reason": "核实",
                        "item_count": 1,
                    },
                },
                "config": {
                    "entry_id": 1,
                    "batch_id": 1,
                    "number": 1,
                    "review_number": 1,
                    "action": "save",
                    "actor_id": 2,
                    "created_at": "2026-12-22T07:26:47.653985+00:00",
                    "change_reason": "首批依据",
                    "values": {
                        "condition": "高温报警",
                        "reset": "人工复位",
                        "rule": "condition",
                        "signal": "轴承温度",
                        "source": "T1",
                    },
                },
                "external": ["signal"],
            },
        ],
        "exemption": {
            "state": "unrecorded",
            "number": 0,
            "reason": "",
            "reference": "",
            "excluded": [],
            "review_number": None,
            "action": "",
            "actor_id": None,
            "created_at": None,
            "change_reason": "",
        },
        "external": [[3, "signal"]],
        "format": 1,
    }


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
