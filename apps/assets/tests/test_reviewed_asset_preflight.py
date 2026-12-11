import hashlib
import io
import re
import zipfile
from dataclasses import FrozenInstanceError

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


class ReviewedAssetPreflightTests(TestCase):
    def preflight(self, pristine: bytes, reviewed: bytes):
        return preflight_reviewed_asset_workbook(
            io.BytesIO(pristine),
            io.BytesIO(reviewed),
            pristine_filename="pristine.xlsx",
            reviewed_filename="reviewed.xlsx",
        )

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
