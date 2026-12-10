import io
from unittest import TestCase

from openpyxl import Workbook

from apps.maintenance.checklist_catalog import (
    ChecklistCadence,
    ChecklistResponsible,
    preflight_checklist_catalog,
)


def checklist_workbook_bytes():
    workbook = Workbook(write_only=True)
    instructions = workbook.create_sheet("Instructions")
    instructions.append(("Task ID", "Task Description\nCN", "Responsible"))
    instructions.append(("Excluded", "说明", "Operator"))
    for sheet_name, header_row, task_id, description, responsible in (
        ("Checklist - Other", 25, "Ot-1", "检查护罩", " MAINTENANCE "),
        ("Checklist - Monthly", 10, "M-1", "检查紧固件", "Maintenance"),
        ("Checklist - Weekly", 7, "W-1", "检查传感器", " oPeRaToR "),
        ("Checklist - Daily", 3, "D-1", "清洁设备", "Operator"),
    ):
        sheet = workbook.create_sheet(sheet_name)
        sheet.append((None, "Checklist instructions"))
        for _ in range(2, header_row):
            sheet.append(())
        sheet.append((None, " Responsible ", None, "Task ID", "Task Description\nCN"))
        sheet.append((None, '="Operator"', None, '="Template"', '="模板"'))
        sheet.append((None, responsible, None, f" {task_id} ", f" {description} "))
        sheet.append(("End of checklist",))
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


class ChecklistCatalogPreflightTests(TestCase):
    def test_parses_valid_catalog_and_skips_adjacent_formula_templates(self):
        result = preflight_checklist_catalog(
            io.BytesIO(checklist_workbook_bytes()), filename="catalog.xlsx"
        )

        self.assertTrue(result.is_valid)
        self.assertEqual(len(result.candidates), 4)
        self.assertEqual(result.candidates, result.items)
        self.assertEqual(result.candidate_count, 4)
        self.assertEqual(result.item_count, 4)
        self.assertEqual(
            [item.cadence for item in result.items],
            [
                ChecklistCadence.DAILY,
                ChecklistCadence.WEEKLY,
                ChecklistCadence.MONTHLY,
                ChecklistCadence.OTHER,
            ],
        )
        self.assertEqual(result.cadence_counts, {"daily": 1, "weekly": 1, "monthly": 1, "other": 1})
        self.assertEqual(result.operator_count, 2)
        self.assertEqual(result.maintenance_count, 2)
        self.assertEqual(result.issues, ())
        self.assertEqual(result.missing_sheet_names, ())
        self.assertEqual(
            result.discovered_sheet_names,
            ("Checklist - Daily", "Checklist - Weekly", "Checklist - Monthly", "Checklist - Other"),
        )
        self.assertEqual(
            [
                (item.sheet_name, item.source_row_number, item.task_id, item.description_cn, item.responsible)
                for item in result.items
            ],
            [
                ("Checklist - Daily", 5, "D-1", "清洁设备", ChecklistResponsible.OPERATOR),
                ("Checklist - Weekly", 9, "W-1", "检查传感器", ChecklistResponsible.OPERATOR),
                ("Checklist - Monthly", 12, "M-1", "检查紧固件", ChecklistResponsible.MAINTENANCE),
                ("Checklist - Other", 27, "Ot-1", "检查护罩", ChecklistResponsible.MAINTENANCE),
            ],
        )
