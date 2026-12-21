import io
import zipfile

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
    def test_error_in_optional_source_header_is_not_silently_dropped(self):
        workbook = Workbook()
        workbook.active.title = "MD_Equipment"
        workbook.active.append(SOURCE_HEADERS)
        workbook.active["E1"] = "#N/A"
        buffer = io.BytesIO()
        workbook.save(buffer)
        workbook.close()
        with self.assertRaisesRegex(imports.InvalidWorkbook, "MD_Equipment!E1"):
            imports.preflight_source_asset_workbook(buffer, filename="source.xlsx")

    def test_source_formula_cache_blocks_excel_errors_but_never_replaces_the_formula(self):
        # openpyxl writes no cached result for a formula. Supply Excel's saved
        # result alongside the formula in the synthetic worksheet XML.
        def with_cache(cell_xml):
            output = io.BytesIO()
            with (
                zipfile.ZipFile(io.BytesIO(source_workbook_bytes())) as original,
                zipfile.ZipFile(output, "w") as copy,
            ):
                for item in original.infolist():
                    content = original.read(item)
                    if item.filename == "xl/worksheets/sheet2.xml":
                        start = content.index(b'<c r="C5"')
                        end = content.index(b"</c>", start) + len(b"</c>")
                        content = content[:start] + cell_xml + content[end:]
                    copy.writestr(item, content)
            return output

        valid = with_cache(b'<c r="C5" t="n"><f>1+1</f><v>2</v></c>')
        result = imports.preflight_source_asset_workbook(valid, filename="source.xlsx")
        self.assertEqual(result.candidates[-1].asset_name, "=1+1")

        invalid = with_cache(b'<c r="C5" t="e"><f>1/0</f><v>#DIV/0!</v></c>')
        with self.assertRaisesRegex(imports.InvalidWorkbook, "MD_Equipment!C5") as raised:
            imports.preflight_source_asset_workbook(invalid, filename="source.xlsx")
        self.assertEqual(raised.exception.issue.original_value, "#DIV/0!")

    def test_excel_error_is_not_projected_as_a_source_candidate(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "MD_Equipment"
        sheet.append(SOURCE_HEADERS)
        sheet.append(("A-1", None, "#REF!"))
        buffer = io.BytesIO()
        workbook.save(buffer)
        workbook.close()
        with self.assertRaisesRegex(imports.InvalidWorkbook, "C2"):
            imports.preflight_source_asset_workbook(buffer, filename="source.xlsx")

    def test_exposes_source_candidates_without_changing_preflight_counts(self):
        result = imports.preflight_source_asset_workbook(
            io.BytesIO(source_workbook_bytes()),
            filename="TE_TPM_Database.xlsx",
        )

        self.assertEqual(result.available_headers, SOURCE_HEADERS)
        self.assertEqual([candidate.row_number for candidate in result.candidates], [3, 4, 5])
        self.assertEqual(result.candidates[0].asset_id, "A-1")
        self.assertEqual(result.candidates[0].asset_id_key, "a-1")
        self.assertEqual(result.candidates[0].asset_name, "Pump A")
        self.assertEqual(result.candidates[0].department_owner, "ASSY")
        self.assertEqual(result.candidate_row_count, 3)
        self.assertEqual(result.distinct_asset_count, 2)
        self.assertEqual(Asset.objects.count(), 0)

    def test_preflight_keeps_its_three_required_header_contract(self):
        headers = ("Asset ID", "Criticality", "Department/Owner")
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "MD_Equipment"
        sheet.append(headers)
        sheet.append(("C-3", "High", "ASSY"))
        buffer = io.BytesIO()
        workbook.save(buffer)

        result = imports.preflight_source_asset_workbook(buffer, filename="source.xlsx")

        self.assertEqual(result.candidate_row_count, 1)
        (candidate,) = result.candidates
        self.assertEqual(candidate.asset_id, "C-3")
        self.assertEqual(candidate.criticality, "High")
        self.assertEqual(candidate.department_owner, "ASSY")
        self.assertIsNone(candidate.parent_asset_id)
        self.assertIsNone(candidate.asset_name)
        self.assertIsNone(candidate.asset_model)
        self.assertIsNone(candidate.manufacturer)
        self.assertIsNone(candidate.serial_number)
        self.assertIsNone(candidate.commissioning_date)
        self.assertIsNone(candidate.physical_location)
        self.assertIsNone(candidate.asset_description)
        self.assertIsNone(candidate.asset_model_mark)
        self.assertEqual(result.available_headers, headers)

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
