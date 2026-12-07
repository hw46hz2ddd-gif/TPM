import io

from django.test import TestCase
from openpyxl import Workbook

from apps.assets.models import Asset
from apps.assets.services import imports


SOURCE_HEADERS = (
    "Asset ID",
    "Parent Asset ID",
    "Asset Name",
    "Asset Model",
    "Manufacturer",
    "Serial Number",
    "Commissioning Date",
    "Criticality",
    "Department/Owner",
    "Physical Location",
    "Asset Description",
    "Asset Model Mark",
)


def source_workbook_bytes():
    workbook = Workbook()
    workbook.active.title = "Instructions"
    workbook.active.append(("This sheet must not be parsed as equipment",))
    sheet = workbook.create_sheet("MD_Equipment")
    sheet.append(SOURCE_HEADERS)
    sheet.append(
        (
            "XXXXXXX",
            "XXXXXXX",
            "Dummy Machine",
            "Dummy Model",
            "Dummy Manufacturer",
            "YYYY",
            2025,
            None,
            "DUMMY",
            "DUMMY",
            "Dummy Machine",
            "Dummy Model",
        )
    )
    sheet.append((" A-1 ", None, "Pump A", "M1", None, None, 2020, None, "ASSY", "L1"))
    sheet.append(("a-1", None, "Pump A conflict", "M2", None, None, 2021, "High", "GRI", "L2"))
    sheet.append(("B-2", None, "Pump B", "M3", None, None, 2022, None, None, "L3"))
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


class SourceAssetWorkbookPreflightTests(TestCase):
    def test_reports_source_quality_without_importing_assets(self):
        preflight = getattr(imports, "preflight_source_asset_workbook", None)
        self.assertTrue(callable(preflight), "source-workbook preflight service is missing")

        result = preflight(
            io.BytesIO(source_workbook_bytes()),
            filename="TE_TPM_Database.xlsx",
        )

        self.assertEqual(result.source_row_count, 4)
        self.assertEqual(result.placeholder_row_numbers, (2,))
        self.assertEqual(result.candidate_row_count, 3)
        self.assertEqual(result.distinct_asset_count, 2)
        self.assertEqual(result.duplicate_group_count, 1)
        self.assertEqual(result.extra_duplicate_row_count, 1)
        self.assertEqual(result.missing_criticality_count, 2)
        self.assertEqual(result.owner_review_count, 3)
        self.assertEqual(result.owner_values, ("ASSY", "GRI"))
        self.assertEqual(len(result.issues), 7)
        self.assertEqual(
            [(issue.row_number, issue.field_name) for issue in result.issues],
            [
                (3, "asset_id"),
                (3, "criticality"),
                (3, "department_owner"),
                (4, "asset_id"),
                (4, "department_owner"),
                (5, "criticality"),
                (5, "department_owner"),
            ],
        )
        self.assertEqual(Asset.objects.count(), 0)
