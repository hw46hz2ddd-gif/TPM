import hashlib
import io
import re
import zipfile
from dataclasses import FrozenInstanceError
from datetime import datetime, time, timedelta

from django.test import TestCase
from openpyxl import load_workbook

from apps.assets.models import Asset, AssetImportBatch, AssetImportIssue
from apps.assets.services.reviewed_asset_preflight import preflight_reviewed_asset_workbook
from apps.assets.services.source_remediation import (
    CONFIRMATION_SHEET,
    DUPLICATE_SHEET,
    build_source_asset_remediation_workbook,
)
from apps.assets.services.imports import InvalidWorkbook
from apps.assets.tests.test_source_preflight import source_workbook_bytes


def remediation_workbook_bytes() -> bytes:
    return build_source_asset_remediation_workbook(
        io.BytesIO(source_workbook_bytes()),
        filename="source.xlsx",
    )


def reviewed_copy(pristine: bytes) -> bytes:
    workbook = load_workbook(io.BytesIO(pristine))
    try:
        sheet = workbook[CONFIRMATION_SHEET]
        headers = [cell.value for cell in sheet[1]]
        sheet.cell(2, headers.index("批准_Asset ID") + 1, "A-1")
        buffer = io.BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()
    finally:
        workbook.close()


def edit_workbook(content: bytes, editor) -> bytes:
    workbook = load_workbook(io.BytesIO(content))
    try:
        editor(workbook)
        buffer = io.BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()
    finally:
        workbook.close()


def understate_dimensions(content: bytes) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(content)) as source, zipfile.ZipFile(output, "w") as target:
        for name in source.namelist():
            part = source.read(name)
            if name in {"xl/worksheets/sheet2.xml", "xl/worksheets/sheet3.xml"}:
                part = re.sub(rb'<dimension ref="[^"]+"', b'<dimension ref="A1"', part)
            target.writestr(name, part)
    return output.getvalue()


def with_macro_marker(content: bytes) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(content)) as source, zipfile.ZipFile(output, "w") as target:
        for name in source.namelist():
            target.writestr(name, source.read(name))
        target.writestr("xl/vbaProject.bin", b"macro marker")
    return output.getvalue()


def with_external_link(content: bytes) -> bytes:
    from openpyxl.packaging.relationship import Relationship
    from openpyxl.workbook.external_link.external import (
        ExternalBook,
        ExternalLink,
        ExternalSheetNames,
    )

    workbook = load_workbook(io.BytesIO(content))
    try:
        link = ExternalLink(
            externalBook=ExternalBook(
                sheetNames=ExternalSheetNames(sheetName=("Sheet1",)),
                id="rId1",
            )
        )
        link.file_link = Relationship(
            Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/externalLinkPath",
            Target="file:///tmp/other.xlsx",
            TargetMode="External",
        )
        workbook._external_links.append(link)
        buffer = io.BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()
    finally:
        workbook.close()


def replace_archive_part(content: bytes, part_name: str, transform) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(content)) as source, zipfile.ZipFile(output, "w") as target:
        for name in source.namelist():
            part = source.read(name)
            if name == part_name:
                part = transform(part)
            target.writestr(name, part)
    return output.getvalue()


def move_second_confirmation_row_far_down(content: bytes) -> bytes:
    def move_row(part: bytes) -> bytes:
        part = re.sub(rb'<dimension ref="A1:([A-Z]+)3"', rb'<dimension ref="A1:\g<1>100"', part)
        part = part.replace(b'<row r="3"', b'<row r="100"')
        return re.sub(rb' r="([A-Z]+)3"', rb' r="\g<1>100"', part)

    return replace_archive_part(content, "xl/worksheets/sheet2.xml", move_row)


def default_approval_rows() -> tuple[dict[str, object], ...]:
    return (
        {
            "批准_Asset ID": "A-1",
            "批准_父资产 ID": None,
            "批准_设备名称": "Pump A",
            "批准_型号": "M1",
            "批准_制造商": "Maker A",
            "批准_序列号": "SER-A",
            "批准_投用日期": 2020,
            "批准_关键度": "A",
            "批准_个人责任人": "Li Wei",
            "批准_位置": "L1",
            "批准_描述": "Primary pump",
            "批准_型号标记": "Mark A",
            "批准_生产线": "Line A",
            "批准_工序": "Cooling",
            "审核备注": "Resolved duplicate source rows.",
        },
        {
            "批准_Asset ID": "B-2",
            "批准_父资产 ID": None,
            "批准_设备名称": "Pump B",
            "批准_型号": "M3",
            "批准_制造商": "Maker B",
            "批准_序列号": "SER-B",
            "批准_投用日期": "2022",
            "批准_关键度": "B",
            "批准_个人责任人": "Zhang Min",
            "批准_位置": "L3",
            "批准_描述": "Backup pump",
            "批准_型号标记": "Mark B",
            "批准_生产线": "Line B",
            "批准_工序": "Transfer",
            "审核备注": "",
        },
    )


def approved_copy(pristine: bytes, rows: tuple[dict[str, object], ...] | None = None) -> bytes:
    values_by_row = rows or default_approval_rows()

    def approve(workbook):
        sheet = workbook[CONFIRMATION_SHEET]
        columns = {cell.value: index for index, cell in enumerate(sheet[1], start=1)}
        for row_number, values in enumerate(values_by_row, start=2):
            for header, value in values.items():
                sheet.cell(row_number, columns[header], value)

    return edit_workbook(pristine, approve)


class ReviewedAssetPreflightTests(TestCase):
    def preflight(self, pristine: bytes, reviewed: bytes):
        return preflight_reviewed_asset_workbook(
            io.BytesIO(pristine),
            io.BytesIO(reviewed),
            pristine_filename="pristine.xlsx",
            reviewed_filename="reviewed.xlsx",
        )

    def test_source_error_code_as_text_survives_remediation(self):
        def set_text(workbook):
            cell = workbook["MD_Equipment"]["E5"]
            cell.value = "#N/A"
            cell.data_type = "s"

        source = edit_workbook(source_workbook_bytes(), set_text)
        pristine = build_source_asset_remediation_workbook(io.BytesIO(source), filename="source.xlsx")
        workbook = load_workbook(io.BytesIO(pristine))
        self.addCleanup(workbook.close)
        cell = workbook[CONFIRMATION_SHEET]["I3"]
        self.assertEqual((cell.value, cell.data_type), ("#N/A", "s"))
        self.assertTrue(self.preflight(pristine, approved_copy(pristine)).ready_for_import_preview)

    def test_approved_error_code_as_text_survives_preview(self):
        from apps.assets.services.reviewed_asset_preview import build_reviewed_asset_import_preview

        def set_text(workbook):
            cell = workbook[CONFIRMATION_SHEET]["U2"]
            cell.value = "#N/A"
            cell.data_type = "s"

        pristine = remediation_workbook_bytes()
        result = self.preflight(pristine, edit_workbook(approved_copy(pristine), set_text))
        self.assertTrue(result.ready_for_import_preview)
        workbook = load_workbook(io.BytesIO(build_reviewed_asset_import_preview(result)))
        self.addCleanup(workbook.close)
        for cell in (workbook["导入预览"]["I2"], workbook["完整批准资产"]["H2"]):
            with self.subTest(sheet=cell.parent.title):
                self.assertEqual((cell.value, cell.data_type), ("#N/A", "s"))

    def test_matching_pair_returns_hashes_stable_rows_and_zero_queries(self):
        # Removing hashes, changing source order, mutating results, or touching ORM breaks this contract.
        pristine = remediation_workbook_bytes()
        reviewed = reviewed_copy(pristine)
        before = (
            Asset.objects.count(),
            AssetImportBatch.objects.count(),
            AssetImportIssue.objects.count(),
        )

        with self.assertNumQueries(0):
            result = preflight_reviewed_asset_workbook(
                io.BytesIO(pristine),
                io.BytesIO(reviewed),
                pristine_filename="pristine.xlsx",
                reviewed_filename="reviewed.xlsx",
            )

        self.assertEqual(result.pristine_sha256, hashlib.sha256(pristine).hexdigest())
        self.assertEqual(result.reviewed_sha256, hashlib.sha256(reviewed).hexdigest())
        self.assertIsInstance(result.approvals, tuple)
        self.assertIsInstance(result.issues, tuple)
        self.assertIsInstance(result.accepted_exceptions, tuple)
        self.assertEqual([row.normalized_id for row in result.approvals], ["a-1", "b-2"])
        self.assertEqual(result.source_row_count, 2)
        self.assertEqual(result.duplicate_group_count, 1)
        self.assertFalse(result.ready_for_import_preview)
        self.assertTrue(result.issues)
        with self.assertRaises(FrozenInstanceError):
            result.approvals[0].asset_code = "changed"
        self.assertEqual(
            (
                Asset.objects.count(),
                AssetImportBatch.objects.count(),
                AssetImportIssue.objects.count(),
            ),
            before,
        )

    def test_changed_reordered_missing_or_extra_source_evidence_is_blocked(self):
        pristine = remediation_workbook_bytes()

        def changed_confirmation(workbook):
            workbook[CONFIRMATION_SHEET]["A2"] = "changed-id"

        def reordered_confirmation(workbook):
            sheet = workbook[CONFIRMATION_SHEET]
            first = [cell.value for cell in sheet[2]]
            second = [cell.value for cell in sheet[3]]
            for column, value in enumerate(second, start=1):
                sheet.cell(2, column, value)
            for column, value in enumerate(first, start=1):
                sheet.cell(3, column, value)

        def missing_confirmation(workbook):
            workbook[CONFIRMATION_SHEET].delete_rows(3)

        def extra_confirmation(workbook):
            sheet = workbook[CONFIRMATION_SHEET]
            sheet.append([cell.value for cell in sheet[2]])

        def changed_duplicate_detail(workbook):
            workbook[DUPLICATE_SHEET]["A2"] = "changed-id"

        for name, editor in (
            ("changed confirmation", changed_confirmation),
            ("reordered confirmation", reordered_confirmation),
            ("missing confirmation", missing_confirmation),
            ("extra confirmation", extra_confirmation),
            ("changed duplicate detail", changed_duplicate_detail),
        ):
            with self.subTest(name=name):
                result = self.preflight(pristine, edit_workbook(pristine, editor))
                self.assertFalse(result.ready_for_import_preview)
                self.assertTrue(any("源证据" in issue.reason for issue in result.issues))

    def test_source_evidence_compares_value_types_not_only_display_text(self):
        pristine = remediation_workbook_bytes()

        def change_type(workbook):
            workbook[DUPLICATE_SHEET]["J2"] = "2020"

        result = self.preflight(pristine, edit_workbook(pristine, change_type))

        self.assertFalse(result.ready_for_import_preview)
        self.assertTrue(
            any(
                issue.field_name == "重复冲突明细!Commissioning Date"
                for issue in result.issues
            )
        )

    def test_understated_dimensions_do_not_hide_extra_rows(self):
        pristine = remediation_workbook_bytes()

        def append_evidence(workbook):
            confirmation = workbook[CONFIRMATION_SHEET]
            confirmation.append([cell.value for cell in confirmation[2]])
            duplicate = workbook[DUPLICATE_SHEET]
            duplicate.append([cell.value for cell in duplicate[2]])

        reviewed = understate_dimensions(edit_workbook(pristine, append_evidence))

        result = self.preflight(pristine, reviewed)

        self.assertFalse(result.ready_for_import_preview)
        self.assertGreaterEqual(sum("额外行" in issue.reason for issue in result.issues), 2)

    def test_mismatched_pristine_reviewed_pair_is_blocked(self):
        pristine = remediation_workbook_bytes()

        def change_source_identity(workbook):
            workbook[CONFIRMATION_SHEET]["A2"] = "different-id"
            workbook[DUPLICATE_SHEET]["A2"] = "different-id"

        other_pristine = edit_workbook(pristine, change_source_identity)
        result = self.preflight(other_pristine, reviewed_copy(pristine))

        self.assertFalse(result.ready_for_import_preview)
        self.assertTrue(any("源证据" in issue.reason for issue in result.issues))

    def test_unsafe_or_wrong_sheet_workbook_raises_without_result(self):
        pristine = remediation_workbook_bytes()

        def rename_sheet(workbook):
            workbook[CONFIRMATION_SHEET].title = "renamed"

        cases = (
            ("macro", with_macro_marker(pristine)),
            ("corrupt", pristine[: len(pristine) // 2]),
            ("renamed", edit_workbook(pristine, rename_sheet)),
        )
        for name, reviewed in cases:
            with self.subTest(name=name), self.assertRaises(InvalidWorkbook):
                self.preflight(pristine, reviewed)

    def test_complete_approvals_build_exact_current_model_projection(self):
        pristine = remediation_workbook_bytes()
        reviewed = approved_copy(pristine)
        before = (
            Asset.objects.count(),
            AssetImportBatch.objects.count(),
            AssetImportIssue.objects.count(),
        )

        with self.assertNumQueries(0):
            result = self.preflight(pristine, reviewed)

        self.assertTrue(result.ready_for_import_preview)
        self.assertEqual([approval.normalized_id for approval in result.approvals], ["a-1", "b-2"])
        first = result.approvals[0]
        self.assertEqual(first.row_number, 2)
        self.assertEqual(first.source_row_numbers, (3, 4))
        self.assertTrue(first.is_duplicate)
        self.assertEqual(first.asset_code, "A-1")
        self.assertEqual(first.parent_asset_code, "")
        self.assertEqual(first.name, "Pump A")
        self.assertEqual(first.model, "M1")
        self.assertEqual(first.manufacturer, "Maker A")
        self.assertEqual(first.serial_number, "SER-A")
        self.assertEqual(first.commissioning_value, 2020)
        self.assertEqual(first.commissioning_year, 2020)
        self.assertEqual(first.criticality, "A")
        self.assertEqual(first.owner_name, "Li Wei")
        self.assertEqual(first.location, "L1")
        self.assertEqual(first.description, "Primary pump")
        self.assertEqual(first.model_mark, "Mark A")
        self.assertEqual(first.production_line, "Line A")
        self.assertEqual(first.process, "Cooling")
        self.assertEqual(first.review_note, "Resolved duplicate source rows.")
        self.assertEqual(result.criticality_counts, (("A", 1), ("B", 1), ("C", 0)))
        self.assertEqual(
            first.import_values(),
            ("A-1", "Pump A", "M1", "L1", 2020, "Li Wei", "Line A", "Cooling", "Maker A"),
        )
        self.assertEqual(
            (
                Asset.objects.count(),
                AssetImportBatch.objects.count(),
                AssetImportIssue.objects.count(),
            ),
            before,
        )

    def test_required_blank_duplicate_id_invalid_criticality_year_and_text_limits_block(self):
        pristine = remediation_workbook_bytes()
        rows = default_approval_rows()
        rows[0]["批准_设备名称"] = "   "
        rows[0]["批准_关键度"] = "D"
        rows[0]["批准_投用日期"] = 0
        rows[0]["批准_型号"] = "M" * 256
        rows[1]["批准_Asset ID"] = " a-1 "

        result = self.preflight(pristine, approved_copy(pristine, rows))

        self.assertFalse(result.ready_for_import_preview)
        fields = {issue.field_name for issue in result.issues}
        self.assertTrue(
            {"批准_设备名称", "批准_关键度", "批准_投用日期", "批准_型号", "批准_Asset ID"}
            <= fields
        )

    def test_asset_ids_must_be_unique_after_approval_text_projection(self):
        pristine = remediation_workbook_bytes()
        cases = (
            (1e-7, "0.0000001"),
            (datetime(2024, 1, 2), "2024-01-02T00:00:00"),
        )

        for first_id, second_id in cases:
            rows = default_approval_rows()
            rows[0]["批准_Asset ID"] = first_id
            rows[1]["批准_Asset ID"] = second_id

            with self.subTest(first_id=first_id, second_id=second_id):
                result = self.preflight(pristine, approved_copy(pristine, rows))

                self.assertFalse(result.ready_for_import_preview)
                self.assertTrue(
                    any(
                        issue.field_name == "批准_Asset ID"
                        and "文本投影" in issue.reason
                        for issue in result.issues
                    )
                )

    def test_preflight_text_projection_matches_serialized_evidence(self):
        pristine = remediation_workbook_bytes()
        rows = default_approval_rows()
        rows[0]["批准_Asset ID"] = 1e-7
        rows[0]["审核备注"] = datetime(2024, 1, 2)

        result = self.preflight(pristine, approved_copy(pristine, rows))

        self.assertTrue(result.ready_for_import_preview)
        self.assertEqual(result.approvals[0].asset_code, "0.0000001")
        self.assertEqual(result.approvals[0].review_note, "2024-01-02T00:00:00")

    def test_unsupported_approval_text_types_are_row_issues_not_preflight_errors(self):
        pristine = remediation_workbook_bytes()
        rows = default_approval_rows()
        rows[0]["批准_Asset ID"] = time(12, 30)
        rows[0]["审核备注"] = timedelta(hours=1)
        rows[1]["批准_关键度"] = "D"

        result = self.preflight(pristine, approved_copy(pristine, rows))

        self.assertEqual(len(result.approvals), 2)
        self.assertFalse(result.ready_for_import_preview)
        self.assertTrue(
            any(
                issue.row_number == 2
                and issue.field_name == "批准_Asset ID"
                and "类型不受支持" in issue.reason
                for issue in result.issues
            )
        )
        self.assertTrue(
            any(
                issue.row_number == 2
                and issue.field_name == "审核备注"
                and "类型不受支持" in issue.reason
                for issue in result.issues
            )
        )
        self.assertTrue(
            any(
                issue.row_number == 3 and issue.field_name == "批准_关键度"
                for issue in result.issues
            )
        )

    def test_duplicate_source_group_requires_review_note(self):
        pristine = remediation_workbook_bytes()
        rows = default_approval_rows()
        rows[0]["审核备注"] = ""

        result = self.preflight(pristine, approved_copy(pristine, rows))

        self.assertFalse(result.ready_for_import_preview)
        self.assertTrue(any(issue.field_name == "审核备注" for issue in result.issues))

    def test_blank_serial_requires_static_review_note(self):
        pristine = remediation_workbook_bytes()
        cases = (("blank", ""), ("whitespace", "   "), ("formula", "=1+1"))
        for name, note in cases:
            rows = default_approval_rows()
            rows[0]["批准_序列号"] = ""
            rows[0]["审核备注"] = note
            with self.subTest(name=name):
                result = self.preflight(pristine, approved_copy(pristine, rows))
                self.assertFalse(result.ready_for_import_preview)
                self.assertTrue(
                    any(issue.field_name in {"批准_序列号", "审核备注"} for issue in result.issues)
                )

        rows = default_approval_rows()
        rows[0]["批准_序列号"] = ""
        rows[0]["审核备注"] = "Serial plate is missing; engineer accepted blank."
        accepted = self.preflight(pristine, approved_copy(pristine, rows))
        self.assertTrue(accepted.ready_for_import_preview)

    def test_blank_parent_is_accepted_and_counted_without_self_reference(self):
        pristine = remediation_workbook_bytes()

        result = self.preflight(pristine, approved_copy(pristine))

        self.assertTrue(result.ready_for_import_preview)
        self.assertEqual(result.blank_parent_count, 2)
        self.assertFalse(any(issue.field_name == "批准_父资产 ID" for issue in result.issues))

    def test_parent_must_reference_approved_asset_and_cannot_self_reference_or_cycle(self):
        pristine = remediation_workbook_bytes()
        cases = (
            ("unknown", "missing", ""),
            ("self", "A-1", ""),
            ("cycle", "B-2", "A-1"),
        )
        for name, first_parent, second_parent in cases:
            rows = default_approval_rows()
            rows[0]["批准_父资产 ID"] = first_parent
            rows[1]["批准_父资产 ID"] = second_parent
            with self.subTest(name=name):
                result = self.preflight(pristine, approved_copy(pristine, rows))
                self.assertFalse(result.ready_for_import_preview)
                self.assertTrue(any(issue.field_name == "批准_父资产 ID" for issue in result.issues))

    def test_formula_approval_cells_block_but_formula_like_static_text_is_preserved(self):
        pristine = remediation_workbook_bytes()
        formula_rows = default_approval_rows()
        formula_rows[1]["批准_描述"] = "=1+1"

        blocked = self.preflight(pristine, approved_copy(pristine, formula_rows))

        self.assertFalse(blocked.ready_for_import_preview)
        self.assertTrue(any("公式" in issue.reason for issue in blocked.issues))

        static_rows = default_approval_rows()
        static_rows[1]["批准_描述"] = "'=1+1"
        accepted = self.preflight(pristine, approved_copy(pristine, static_rows))
        self.assertTrue(accepted.ready_for_import_preview)
        self.assertEqual(accepted.approvals[1].description, "'=1+1")

    def test_excel_errors_block_approval_and_cannot_justify_a_missing_serial(self):
        pristine = remediation_workbook_bytes()
        rows = default_approval_rows()
        rows[0]["批准_个人责任人"] = "#N/A"
        rows[1]["批准_序列号"] = ""
        rows[1]["审核备注"] = "#REF!"
        result = self.preflight(pristine, approved_copy(pristine, rows))

        self.assertFalse(result.ready_for_import_preview)
        self.assertEqual(result.accepted_exceptions, ())
        locations = {(issue.row_number, issue.field_name) for issue in result.issues}
        self.assertIn((2, "批准_个人责任人"), locations)
        self.assertIn((3, "审核备注"), locations)
        self.assertIn((3, "批准_序列号"), locations)

    def test_excel_error_in_the_summary_is_not_ignored(self):
        pristine = remediation_workbook_bytes()
        changed = edit_workbook(
            approved_copy(pristine), lambda book: book["说明与摘要"].cell(2, 2, "#DIV/0!")
        )
        with self.assertRaisesRegex(InvalidWorkbook, "B2"):
            self.preflight(pristine, changed)

    def test_extra_confirmation_column_data_or_formula_is_rejected(self):
        pristine = remediation_workbook_bytes()
        reviewed = approved_copy(pristine)
        for value in ("=1+1", "extra"):
            with self.subTest(value=value):
                changed = edit_workbook(
                    reviewed, lambda book: book[CONFIRMATION_SHEET].cell(2, 32, value)
                )
                with self.assertRaisesRegex(InvalidWorkbook, "AF2"):
                    self.preflight(pristine, changed)

    def test_accepted_serial_exception_is_counted_and_does_not_invent_a_value(self):
        pristine = remediation_workbook_bytes()
        rows = default_approval_rows()
        rows[1]["批准_序列号"] = ""
        rows[1]["审核备注"] = "No serial plate; approved as an explicit exception."

        result = self.preflight(pristine, approved_copy(pristine, rows))

        self.assertTrue(result.ready_for_import_preview)
        self.assertEqual(result.blank_serial_count, 1)
        self.assertEqual(result.approvals[1].serial_number, "")
        self.assertEqual(len(result.accepted_exceptions), 1)
        self.assertEqual(result.accepted_exceptions[0].field_name, "批准_序列号")

    def test_pristine_role_rejects_completed_review_workbooks(self):
        pristine = remediation_workbook_bytes()
        reviewed = approved_copy(pristine)

        for name, baseline in (
            ("same reviewed file", reviewed),
            ("separately saved reviewed copy", edit_workbook(reviewed, lambda workbook: None)),
        ):
            with self.subTest(name=name), self.assertRaisesRegex(InvalidWorkbook, "原始整改表.*批准"):
                self.preflight(baseline, reviewed)

    def test_duplicate_detail_supplementary_cells_are_not_ignored(self):
        pristine = remediation_workbook_bytes()

        def add_supplementary_evidence(workbook):
            sheet = workbook[DUPLICATE_SHEET]
            sheet.cell(2, sheet.max_column + 1, "supplementary evidence")

        result = self.preflight(pristine, edit_workbook(pristine, add_supplementary_evidence))

        self.assertFalse(result.ready_for_import_preview)
        self.assertTrue(any(issue.field_name == "重复冲突明细!列16" for issue in result.issues))

    def test_summary_formula_and_lazy_summary_parse_error_are_rejected(self):
        pristine = remediation_workbook_bytes()

        def add_summary_formula(workbook):
            workbook["说明与摘要"]["B1"] = "=1+1"

        malformed_summary = replace_archive_part(
            pristine,
            "xl/worksheets/sheet1.xml",
            lambda part: part.replace(b"</worksheet>", b"<broken>"),
        )
        for name, reviewed in (
            ("formula", edit_workbook(pristine, add_summary_formula)),
            ("external link", with_external_link(pristine)),
            ("lazy parse error", malformed_summary),
        ):
            with self.subTest(name=name), self.assertRaises(InvalidWorkbook):
                self.preflight(pristine, reviewed)

    def test_serialized_projection_ids_remain_unique_and_within_model_limits(self):
        pristine = remediation_workbook_bytes()
        collision_rows = default_approval_rows()
        collision_rows[0]["批准_Asset ID"] = "+Pump"
        collision_rows[1]["批准_Asset ID"] = "'+Pump"
        collision = self.preflight(pristine, approved_copy(pristine, collision_rows))

        self.assertFalse(collision.ready_for_import_preview)
        self.assertTrue(any("序列化" in issue.reason and issue.field_name == "批准_Asset ID" for issue in collision.issues))

        long_rows = default_approval_rows()
        long_rows[1]["批准_设备名称"] = "+" + "A" * 254
        too_long = self.preflight(pristine, approved_copy(pristine, long_rows))
        self.assertFalse(too_long.ready_for_import_preview)
        self.assertTrue(any("序列化后" in issue.reason and issue.field_name == "批准_设备名称" for issue in too_long.issues))

    def test_sparse_review_rows_do_not_expand_into_synthetic_approvals(self):
        pristine = remediation_workbook_bytes()
        sparse_reviewed = move_second_confirmation_row_far_down(approved_copy(pristine))

        result = self.preflight(pristine, sparse_reviewed)

        self.assertLessEqual(len(result.approvals), 2)
        self.assertLess(len(result.issues), 20)
        self.assertFalse(result.ready_for_import_preview)

    def test_blocked_control_counts_come_from_pristine_and_accepted_exceptions(self):
        pristine = remediation_workbook_bytes()

        def drop_second_review_row(workbook):
            workbook[CONFIRMATION_SHEET].delete_rows(3)

        result = self.preflight(pristine, edit_workbook(pristine, drop_second_review_row))

        self.assertFalse(result.ready_for_import_preview)
        self.assertEqual(result.source_row_count, 2)
        self.assertEqual(result.duplicate_group_count, 1)
        self.assertEqual(result.blank_serial_count, 0)
