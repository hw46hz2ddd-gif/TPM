import io
import sys
import zipfile
from unittest import TestCase
from unittest.mock import patch

from openpyxl import Workbook

from apps.common.workbooks import WorkbookReadError, open_xlsx_workbook


def workbook_bytes():
    workbook = Workbook()
    workbook.active["A1"] = "=1+1"
    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def replace_archive_part(content, part_name, part_data):
    stream = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(content)) as source, zipfile.ZipFile(stream, "w") as target:
        for name in source.namelist():
            if name != part_name:
                target.writestr(name, source.read(name))
        target.writestr(part_name, part_data)
    return stream.getvalue()


class SafeWorkbookReaderTests(TestCase):
    def test_translates_failure_on_either_rewind(self):
        class FailingRewind(io.BytesIO):
            def __init__(self, content, fail_on):
                super().__init__(content)
                self.remaining = fail_on

            def seek(self, offset, whence=io.SEEK_SET):
                if (offset, whence) == (0, io.SEEK_SET):
                    self.remaining -= 1
                    if self.remaining == 0:
                        raise OSError("rewind failed")
                return super().seek(offset, whence)

        for fail_on in (1, 2):
            with self.subTest(fail_on=fail_on):
                with self.assertRaises(WorkbookReadError) as raised:
                    open_xlsx_workbook(FailingRewind(workbook_bytes(), fail_on), filename="stream.xlsx")
                self.assertEqual(raised.exception.reason, "无法打开工作簿，请检查文件格式。")
                self.assertEqual(raised.exception.original_value, "stream.xlsx")
                self.assertIsInstance(raised.exception.__cause__, OSError)

    def test_rejects_macro_free_template_disguised_as_xlsx(self):
        template = Workbook()
        template.template = True
        stream = io.BytesIO()
        template.save(stream)

        with self.assertRaises(WorkbookReadError) as raised:
            self.addCleanup(open_xlsx_workbook(stream, filename="template.xlsx").close)
        self.assertEqual(raised.exception.reason, "只支持 .xlsx 格式的工作簿。")
        self.assertEqual(raised.exception.original_value, "template.xlsx")

    def test_missing_defusedxml_reports_the_optional_dependency(self):
        stream = io.BytesIO(workbook_bytes())
        with patch.dict(sys.modules, {"defusedxml": None}), self.assertRaises(WorkbookReadError) as raised:
            open_xlsx_workbook(stream, filename="catalog.xlsx")
        self.assertEqual(raised.exception.reason, "XLSX 导入依赖未安装，请启用 equipment-register 可选依赖。")
        self.assertIsInstance(raised.exception.__cause__, ImportError)

    def test_reports_macro_marker_when_manifest_is_missing(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("xl/vbaProject.bin", b"marker")

        filename = "missing-manifest.xlsx"
        with self.assertRaises(WorkbookReadError) as raised:
            open_xlsx_workbook(stream, filename=filename)

        self.assertEqual(raised.exception.reason, "不接受包含宏的工作簿。")
        self.assertEqual(raised.exception.original_value, filename)

    def test_rejects_ambiguous_content_types_manifest(self):
        stream = io.BytesIO(workbook_bytes())
        with zipfile.ZipFile(stream, "a") as archive:
            archive.writestr("[content_types].xml", archive.read("[Content_Types].xml"))

        filename = "ambiguous-catalog.xlsx"
        with self.assertRaises(WorkbookReadError) as raised:
            self.addCleanup(open_xlsx_workbook(stream, filename=filename).close)

        self.assertEqual(raised.exception.reason, "无法读取工作簿，请检查文件格式或内容。")
        self.assertEqual(raised.exception.original_value, filename)

    def test_opens_xlsx_from_nonzero_stream_position(self):
        stream = io.BytesIO(workbook_bytes())
        stream.seek(len(stream.getvalue()))

        workbook = open_xlsx_workbook(stream, filename="catalog.xlsx")
        self.addCleanup(workbook.close)

        self.assertTrue(workbook.read_only)
        self.assertEqual(workbook.sheetnames, ["Sheet"])
        self.assertEqual(workbook["Sheet"]["A1"].value, "=1+1")

    def test_rejects_non_xlsx_macro_corrupt_and_unsafe_content_types(self):
        valid = workbook_bytes()
        content_types_name = "[Content_Types].xml"
        macro_content_types = (
            b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            b'<Override PartName="/xl/workbook.xml" '
            b'ContentType="application/vnd.ms-excel.sheet.macroEnabled.main+xml"/>'
            b'</Types>'
        )
        entity_content_types = (
            b'<!DOCTYPE Types [<!ENTITY sample "application/xml">]>'
            b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            b'<Default Extension="xml" ContentType="&sample;"/>'
            b'</Types>'
        )
        unsupported_type = "只支持 .xlsx 格式的工作簿。"
        contains_macro = "不接受包含宏的工作簿。"
        cannot_open = "无法打开工作簿，请检查文件格式。"
        cannot_read = "无法读取工作簿，请检查文件格式或内容。"
        cases = (
            ("catalog.csv", b"plain text", unsupported_type),
            ("catalog.xlsm", valid, unsupported_type),
            ("plain.xlsx", b"plain text", cannot_open),
            ("macro.xlsx", replace_archive_part(valid, "xl/vbaProject.bin", b"marker"), contains_macro),
            (
                "macro-content-type.xlsx",
                replace_archive_part(valid, content_types_name, macro_content_types),
                contains_macro,
            ),
            ("corrupt.xlsx", valid[: len(valid) // 2], cannot_open),
            (
                "malformed-content-types.xlsx",
                replace_archive_part(valid, content_types_name, b"<Types>"),
                cannot_read,
            ),
            (
                "entity-content-types.xlsx",
                replace_archive_part(valid, content_types_name, entity_content_types),
                cannot_read,
            ),
        )

        for filename, content, reason in cases:
            with self.subTest(filename=filename):
                with self.assertRaises(WorkbookReadError) as raised:
                    open_xlsx_workbook(io.BytesIO(content), filename=filename)

                self.assertEqual(raised.exception.reason, reason)
                self.assertEqual(raised.exception.original_value, filename)
