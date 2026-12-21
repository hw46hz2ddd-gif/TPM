import csv
import io
import re
import zipfile
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.db.models.query import QuerySet
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook, load_workbook
from openpyxl.xml import DEFUSEDXML

from apps.assets.models import Asset, AssetImportBatch, AssetImportIssue
from apps.assets.services.imports import (
    build_asset_template,
    build_import_report,
    import_asset_workbook,
    parse_commissioning_year,
)


CHINESE_HEADERS = (
    "设备编号",
    "设备名称",
    "型号",
    "位置",
    "投用年份",
    "设备责任人",
    "所属产线",
    "所属工序",
    "制造商",
)
ENGLISH_HEADERS = (
    "asset_code",
    "name",
    "model",
    "location",
    "commissioning_year",
    "owner_name",
    "production_line",
    "process",
    "manufacturer",
)
VALID_ROW = ("P-100", "Cooling pump", "CP-100", "Room 1", 2024, "Li Wei", "Line A", "Cooling", "Works")


def xlsx_bytes(headers=CHINESE_HEADERS, rows=(VALID_ROW,)):
    workbook = Workbook()
    sheet = workbook.active
    if headers:
        sheet.append(headers)
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def upload(content, filename="assets.xlsx"):
    return SimpleUploadedFile(
        filename,
        content,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def workbook_with_formula():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(CHINESE_HEADERS)
    sheet.append(("P-100", "=1+1", "CP-100", "Room 1", 2024, "Li Wei", None, None, None))
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def workbook_with_macro_marker(content):
    source = io.BytesIO(content)
    output = io.BytesIO()
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(output, "w") as copy:
        for item in original.infolist():
            copy.writestr(item, original.read(item.filename))
        copy.writestr("xl/vbaProject.bin", b"macro marker")
    return output.getvalue()


def workbook_with_custom_macro_part(content):
    source = io.BytesIO(content)
    output = io.BytesIO()
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(output, "w") as copy:
        for item in original.infolist():
            value = original.read(item.filename)
            if item.filename == "[Content_Types].xml":
                declaration = (
                    b'<Override PartName="/xl/workbook.xml" '
                    b'ContentType="application/vnd.ms-excel.sheet.macroEnabled.main+xml"/>'
                    b'<Override PartName="/xl/customMacro.bin" '
                    b'ContentType="application/vnd.ms-office.vbaProject"/>'
                )
                value = value.replace(b"</Types>", declaration + b"</Types>")
            copy.writestr(item, value)
        copy.writestr("xl/customMacro.bin", b"macro marker")
    return output.getvalue()


def workbook_with_xml_entity(content):
    source = io.BytesIO(content)
    output = io.BytesIO()
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(output, "w") as copy:
        for item in original.infolist():
            value = original.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                value = (
                    b'<?xml version="1.0" encoding="UTF-8"?>'
                    b'<!DOCTYPE worksheet [<!ENTITY boom "unsafe">]>'
                    b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    b'<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>&boom;</t>'
                    b'</is></c></row></sheetData></worksheet>'
                )
            copy.writestr(item, value)
    return output.getvalue()


def workbook_with_understated_dimensions(content):
    source = io.BytesIO(content)
    output = io.BytesIO()
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(output, "w") as copy:
        for item in original.infolist():
            value = original.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                value, replacements = re.subn(
                    rb'<dimension ref="[^"]+"',
                    b'<dimension ref="A1:I2"',
                    value,
                    count=1,
                )
                if replacements != 1:
                    raise AssertionError("expected an XLSX worksheet dimension")
            copy.writestr(item, value)
    return output.getvalue()


class AssetWorkbookImportTests(TestCase):
    def test_review_preview_upload_fails_without_creating_partial_assets(self):
        from apps.assets.services.reviewed_asset_preview import build_reviewed_asset_import_preview
        from apps.assets.tests.test_reviewed_asset_preview import approved_result

        content = build_reviewed_asset_import_preview(approved_result())
        response = self.client.post(
            reverse("assets:import"), {"workbook": upload(content)}, follow=True
        )

        batch = AssetImportBatch.objects.get()
        self.assertEqual(batch.status, AssetImportBatch.Status.FAILED)
        self.assertEqual(batch.imported_count, 0)
        self.assertFalse(Asset.objects.exists())
        self.assertContains(response, "受控导入")
        self.assertIn("预览", build_import_report(batch).decode("utf-8-sig"))

    def test_new_preview_stays_blocked_when_all_tabs_are_renamed(self):
        from apps.assets.services.reviewed_asset_preview import build_reviewed_asset_import_preview
        from apps.assets.tests.test_reviewed_asset_preview import approved_result

        content = build_reviewed_asset_import_preview(approved_result())
        workbook = load_workbook(io.BytesIO(content))
        for index, sheet in enumerate(workbook):
            sheet.title = f"Sheet{index}"
        buffer = io.BytesIO()
        workbook.save(buffer)
        workbook.close()
        batch = import_asset_workbook(buffer, filename="equipment.xlsx")
        self.assertEqual(batch.status, AssetImportBatch.Status.FAILED)
        self.assertFalse(Asset.objects.exists())

    def test_legacy_preview_sheets_are_recognized_without_file_metadata(self):
        for first, others in (
            ("导入预览", ()),
            ("设备台账", ("完整批准资产", "预检摘要", "预检问题")),
            ("设备台账", ("完整批准资产", "预检摘要")),
        ):
            with self.subTest(first=first, others=others):
                row = (first, *VALID_ROW[1:])
                workbook = load_workbook(io.BytesIO(xlsx_bytes(rows=(row,))))
                workbook.active.title = first
                for name in others:
                    workbook.create_sheet(name)
                buffer = io.BytesIO()
                workbook.save(buffer)
                workbook.close()
                batch = import_asset_workbook(buffer, filename="renamed.xlsx")
                self.assertEqual(batch.status, AssetImportBatch.Status.FAILED)
                self.assertIn("受控导入", batch.issues.get().reason)
                self.assertFalse(Asset.objects.exists())

    def test_legacy_preview_with_renamed_tabs_still_requires_controlled_import(self):
        from apps.assets.services.reviewed_asset_preview import build_reviewed_asset_import_preview
        from apps.assets.tests.test_reviewed_asset_preview import approved_result

        content = build_reviewed_asset_import_preview(approved_result())
        workbook = load_workbook(io.BytesIO(content))
        workbook.properties.identifier = None
        for index, sheet in enumerate(workbook):
            sheet.title = f"Old{index}"
        buffer = io.BytesIO()
        workbook.save(buffer)
        workbook.close()

        batch = import_asset_workbook(buffer, filename="equipment.xlsx")
        self.assertEqual(batch.status, AssetImportBatch.Status.FAILED)
        self.assertIn("受控导入", batch.issues.get().reason)
        self.assertFalse(Asset.objects.exists())

    def test_approval_headers_alone_do_not_block_an_ordinary_multisheet_import(self):
        from apps.assets.tests.test_reviewed_asset_preview import FULL_APPROVAL_HEADERS

        workbook = load_workbook(io.BytesIO(xlsx_bytes()))
        workbook.create_sheet("对照").append(FULL_APPROVAL_HEADERS)
        workbook.create_sheet("说明").append(("预检状态", "已核实"))
        buffer = io.BytesIO()
        workbook.save(buffer)
        workbook.close()

        batch = import_asset_workbook(buffer, filename="equipment.xlsx")
        self.assertEqual(batch.imported_count, 1)

    def test_ordinary_first_sheet_with_unrelated_tabs_still_imports(self):
        workbook = load_workbook(io.BytesIO(xlsx_bytes()))
        workbook.create_sheet("说明")
        buffer = io.BytesIO()
        workbook.save(buffer)
        workbook.close()
        batch = import_asset_workbook(buffer, filename="preview.xlsx")
        self.assertEqual(batch.imported_count, 1)

    def test_optional_excel_error_header_is_located_in_page_and_csv(self):
        content = xlsx_bytes(headers=(*CHINESE_HEADERS[:-1], "#N/A"))
        response = self.client.post(
            reverse("assets:import"), {"workbook": upload(content)}, follow=True
        )
        batch = AssetImportBatch.objects.get()
        self.assertEqual(batch.status, AssetImportBatch.Status.FAILED)
        self.assertFalse(Asset.objects.exists())
        self.assertContains(response, "I1")
        self.assertContains(response, "Excel 错误值")
        report = list(csv.reader(io.StringIO(build_import_report(batch).decode("utf-8-sig"))))
        self.assertEqual(report[1][:3], ["1", "表头", "#N/A"])
        self.assertIn("I1", report[1][3])
        self.assertIn("Excel 错误值", report[1][3])

    def test_literal_excel_error_text_in_optional_field_is_preserved(self):
        workbook = load_workbook(io.BytesIO(xlsx_bytes()))
        cell = workbook.active["I2"]
        cell.value = "#N/A"
        cell.data_type = "s"
        buffer = io.BytesIO()
        workbook.save(buffer)
        workbook.close()

        batch = import_asset_workbook(buffer, filename="assets.xlsx")
        self.assertEqual(batch.imported_count, 1)
        self.assertEqual(Asset.objects.get().manufacturer, "#N/A")

    def test_excel_errors_in_required_and_optional_cells_block_the_whole_batch(self):
        bad = ("P-101", "Pump", "M", "Bay", 2024, "#N/A", "L", "P", "#REF!")
        batch = import_asset_workbook(
            upload(xlsx_bytes(rows=(VALID_ROW, bad))), filename="assets.xlsx"
        )
        self.assertEqual(batch.status, AssetImportBatch.Status.FAILED)
        self.assertFalse(Asset.objects.exists())
        self.assertCountEqual(
            batch.issues.values_list("row_number", "field_name", "original_value"),
            [(3, "owner_name", "#N/A"), (3, "manufacturer", "#REF!")],
        )

    def test_public_commissioning_year_parser_preserves_import_semantics(self):
        self.assertEqual(parse_commissioning_year(2024), 2024)
        self.assertEqual(parse_commissioning_year(" 2024 "), 2024)
        self.assertEqual(parse_commissioning_year(2024.0), 2024)
        for value in (True, 0, -1, 2024.5, "2024-01-01", 2_147_483_648):
            with self.subTest(value=value):
                self.assertIsNone(parse_commissioning_year(value))

    def test_understated_sheet_dimensions_do_not_skip_trailing_invalid_rows(self):
        invalid_row = ("P-200", "Bad row", "M-2", "", "20xx", "Owner", "Line B", "Cooling", "Works")
        content = workbook_with_understated_dimensions(xlsx_bytes(rows=(VALID_ROW, invalid_row)))

        batch = import_asset_workbook(upload(content), filename="understated-dimensions.xlsx")

        self.assertEqual(batch.status, AssetImportBatch.Status.FAILED)
        self.assertEqual(batch.imported_count, 0)
        self.assertEqual(Asset.objects.count(), 0)
        self.assertTrue(
            batch.issues.filter(row_number=3, field_name="location").exists()
        )

    def test_blank_trailing_optional_cells_are_treated_as_empty(self):
        batch = import_asset_workbook(
            upload(xlsx_bytes(rows=(VALID_ROW[:6],))), filename="blank-optionals.xlsx"
        )

        self.assertEqual(batch.status, AssetImportBatch.Status.SUCCESS)
        asset = Asset.objects.get()
        self.assertEqual(asset.production_line, "")
        self.assertEqual(asset.process, "")
        self.assertEqual(asset.manufacturer, "")

    def test_valid_workbook_imports_every_row_and_records_success_batch(self):
        content = xlsx_bytes(
            rows=(VALID_ROW, ("F-200", "Axial fan", "AF-20", "Room 2", 2021, "Zhang Min", "Line B", "Air", "Works"))
        )

        batch = import_asset_workbook(upload(content), filename="pilot.xlsx")

        self.assertEqual(batch.status, AssetImportBatch.Status.SUCCESS)
        self.assertEqual(batch.imported_count, 2)
        self.assertEqual(batch.issue_count, 0)
        self.assertEqual(batch.uploaded_filename, "pilot.xlsx")
        self.assertEqual(Asset.objects.count(), 2)
        self.assertEqual(Asset.objects.get(asset_code="P-100").owner_name, "Li Wei")

    def test_template_contains_chinese_headers_and_import_accepts_aliases(self):
        workbook = load_workbook(io.BytesIO(build_asset_template()), read_only=True, data_only=True)
        self.assertEqual(tuple(cell.value for cell in next(workbook.active.iter_rows())), CHINESE_HEADERS)
        workbook.close()

        batch = import_asset_workbook(
            upload(xlsx_bytes(headers=ENGLISH_HEADERS)), filename="english-aliases.xlsx"
        )

        self.assertEqual(batch.status, AssetImportBatch.Status.SUCCESS)
        self.assertEqual(Asset.objects.get().asset_code, "P-100")

    def test_missing_required_values_invalid_year_and_duplicates_write_zero_assets(self):
        rows = (
            VALID_ROW,
            ("P-200", "Bad row", "M-2", "", "20xx", "Owner", None, None, None),
            ("P-300", "Zero year", "M-3", "Room 3", 0, "Owner", None, None, None),
        )

        batch = import_asset_workbook(upload(xlsx_bytes(rows=rows)), filename="invalid-rows.xlsx")

        self.assertEqual(batch.status, AssetImportBatch.Status.FAILED)
        self.assertEqual(batch.imported_count, 0)
        self.assertEqual(Asset.objects.count(), 0)
        issues = list(batch.issues.order_by("row_number", "field_name"))
        self.assertTrue(any(issue.row_number == 3 and issue.field_name == "location" for issue in issues))
        self.assertTrue(any(issue.row_number == 3 and issue.field_name == "commissioning_year" for issue in issues))
        self.assertTrue(any(issue.row_number == 4 and issue.field_name == "commissioning_year" for issue in issues))

    def test_commissioning_year_outside_database_integer_range_is_reported(self):
        row = ("P-100", "Cooling pump", "CP-100", "Room 1", 2_147_483_648, "Li Wei", None, None, None)

        batch = import_asset_workbook(upload(xlsx_bytes(rows=(row,))), filename="large-year.xlsx")

        self.assertEqual(batch.status, AssetImportBatch.Status.FAILED)
        self.assertEqual(batch.imported_count, 0)
        self.assertEqual(Asset.objects.count(), 0)
        self.assertEqual(batch.issues.get().field_name, "commissioning_year")

    def test_database_duplicate_and_casefolded_file_duplicate_are_reported(self):
        Asset.objects.create(
            asset_code="Existing",
            name="Existing pump",
            model="M-1",
            location="Room 1",
            commissioning_year=2020,
            owner_name="Owner",
        )
        rows = (
            ("existing", "Database collision", "M-2", "Room 2", 2021, "Owner", None, None, None),
            ("New-1", "New pump", "M-3", "Room 3", 2022, "Owner", None, None, None),
            ("new-1", "Repeated pump", "M-4", "Room 4", 2023, "Owner", None, None, None),
        )

        batch = import_asset_workbook(upload(xlsx_bytes(rows=rows)), filename="duplicates.xlsx")

        self.assertEqual(batch.status, AssetImportBatch.Status.FAILED)
        self.assertEqual(batch.imported_count, 0)
        self.assertEqual(Asset.objects.count(), 1)
        self.assertEqual(batch.issues.count(), 2)
        self.assertEqual(set(batch.issues.values_list("field_name", flat=True)), {"asset_code"})

    def test_unknown_missing_repeated_headers_and_empty_sheet_fail(self):
        cases = (
            (CHINESE_HEADERS + ("Unmapped",), (VALID_ROW + ("extra",),), "unknown-header.xlsx"),
            (CHINESE_HEADERS[1:], (VALID_ROW[1:],), "missing-header.xlsx"),
            (CHINESE_HEADERS + ("asset_code",), (VALID_ROW + ("P-200",),), "repeated-header.xlsx"),
            ((), (), "empty-sheet.xlsx"),
        )

        for headers, rows, filename in cases:
            with self.subTest(filename=filename):
                batch = import_asset_workbook(
                    upload(xlsx_bytes(headers=headers, rows=rows), filename), filename=filename
                )
                self.assertEqual(batch.status, AssetImportBatch.Status.FAILED)
                self.assertGreater(batch.issue_count, 0)
                self.assertEqual(batch.imported_count, 0)
        self.assertEqual(Asset.objects.count(), 0)

    def test_unsupported_extension_formula_macro_corrupt_and_xml_entity_inputs_are_rejected(self):
        valid = xlsx_bytes()
        cases = (
            (b"plain text", "assets.csv"),
            (valid, "assets.xlsm"),
            (workbook_with_macro_marker(valid), "macro-marker.xlsx"),
            (workbook_with_custom_macro_part(valid), "custom-macro-part.xlsx"),
            (workbook_with_formula(), "formula.xlsx"),
            (b"not a workbook", "corrupt.xlsx"),
            (workbook_with_xml_entity(valid), "xml-entity.xlsx"),
        )

        self.assertTrue(DEFUSEDXML)
        for content, filename in cases:
            with self.subTest(filename=filename):
                batch = import_asset_workbook(upload(content, filename), filename=filename)
                self.assertEqual(batch.status, AssetImportBatch.Status.FAILED)
                self.assertEqual(batch.imported_count, 0)
                self.assertGreater(batch.issue_count, 0)
        self.assertEqual(Asset.objects.count(), 0)

    def test_import_rolls_back_rows_written_before_unique_conflict(self):
        second_row = ("F-200", "Axial fan", "AF-20", "Room 2", 2021, "Zhang Min", None, None, None)
        real_bulk_create = QuerySet.bulk_create

        def insert_one_then_conflict(queryset, objects, **kwargs):
            if queryset.model is not Asset:
                return real_bulk_create(queryset, objects, **kwargs)
            real_bulk_create(queryset, objects[:1], **kwargs)
            raise IntegrityError("simulated concurrent duplicate")

        with mock.patch(
            "django.db.models.query.QuerySet.bulk_create",
            autospec=True,
            side_effect=insert_one_then_conflict,
        ):
            batch = import_asset_workbook(
                upload(xlsx_bytes(rows=(VALID_ROW, second_row))), filename="racing.xlsx"
            )

        self.assertEqual(batch.status, AssetImportBatch.Status.FAILED)
        self.assertEqual(batch.imported_count, 0)
        self.assertEqual(Asset.objects.count(), 0)
        self.assertEqual(batch.issue_count, 1)
        self.assertIsNone(batch.issues.get().row_number)

    def test_report_csv_neutralizes_spreadsheet_formula_prefixes(self):
        batch = AssetImportBatch.objects.create(
            uploaded_filename="unsafe.xlsx", status=AssetImportBatch.Status.FAILED
        )
        formula_values = ("=1+1", "+1", "-1", "@SUM(A1:A2)")
        AssetImportIssue.objects.bulk_create(
            [
                AssetImportIssue(
                    batch=batch,
                    row_number=index + 2,
                    field_name="name",
                    original_value=value,
                    reason="invalid value",
                )
                for index, value in enumerate(formula_values)
            ]
        )

        report = build_import_report(batch).decode("utf-8-sig")
        rows = list(csv.reader(io.StringIO(report)))

        self.assertEqual([row[2] for row in rows[1:]], [f"'{value}" for value in formula_values])
        self.assertEqual(
            list(batch.issues.order_by("row_number").values_list("original_value", flat=True)),
            list(formula_values),
        )

    def test_upload_summary_and_csv_download_routes(self):
        form = self.client.get(reverse("assets:import"))
        self.assertContains(form, "校验通过后会立即导入全部设备")
        self.assertContains(form, '<button type="submit">校验并导入设备</button>', html=True)

        template_response = self.client.get(reverse("assets:template"))
        self.assertEqual(template_response.status_code, 200)
        self.assertIn(".xlsx", template_response["Content-Disposition"])

        invalid_row = ("P-100", "Cooling pump", "CP-100", "", 2024, "Li Wei", None, None, None)
        response = self.client.post(
            reverse("assets:import"),
            {"workbook": upload(xlsx_bytes(rows=(invalid_row,)))},
        )
        self.assertEqual(response.status_code, 302)
        batch = AssetImportBatch.objects.get()

        batch_response = self.client.get(
            reverse("assets:import_batch", kwargs={"batch_id": batch.pk})
        )
        self.assertEqual(batch_response.status_code, 200)
        self.assertContains(batch_response, "导入失败")
        self.assertContains(batch_response, "location")

        report_response = self.client.get(
            reverse("assets:import_report", kwargs={"batch_id": batch.pk})
        )
        self.assertEqual(report_response.status_code, 200)
        self.assertIn(".csv", report_response["Content-Disposition"])
        self.assertIn("位置".encode(), report_response.content)
