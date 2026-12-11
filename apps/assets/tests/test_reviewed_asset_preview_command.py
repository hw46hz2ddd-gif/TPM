import io
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from openpyxl import load_workbook

from apps.assets.models import Asset, AssetImportBatch, AssetImportIssue
from apps.assets.management import workbook_outputs as output_module
from apps.assets.tests.test_reviewed_asset_preflight import (
    approved_copy,
    remediation_workbook_bytes,
    reviewed_copy,
    with_macro_marker,
)


@contextmanager
def failing_output_writes():
    real_temporary_file = output_module.NamedTemporaryFile

    class FailingWriter:
        def __init__(self, stream):
            self.stream = stream
            self.name = stream.name

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.stream.close()

        def write(self, content):
            self.stream.write(content[:2])
            self.stream.flush()
            raise OSError("disk write failed")

    def open_stream(*args, **kwargs):
        return FailingWriter(real_temporary_file(*args, **kwargs))

    with patch.object(output_module, "NamedTemporaryFile", open_stream):
        yield


class ReviewedAssetPreviewCommandTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.pristine = self.directory / "pristine.xlsx"
        self.reviewed = self.directory / "reviewed.xlsx"
        self.output = self.directory / "preview.xlsx"
        pristine = remediation_workbook_bytes()
        self.pristine.write_bytes(pristine)
        self.reviewed.write_bytes(approved_copy(pristine))

    def test_command_creates_reopenable_preview_with_zero_database_writes(self):
        stdout = io.StringIO()
        before = (
            Asset.objects.count(),
            AssetImportBatch.objects.count(),
            AssetImportIssue.objects.count(),
        )

        with self.assertNumQueries(0):
            call_command(
                "build_reviewed_asset_import_preview",
                str(self.pristine),
                str(self.reviewed),
                str(self.output),
                stdout=stdout,
            )

        self.assertIn(f"Created import preview: {self.output.resolve()}", stdout.getvalue())
        with self.output.open("rb") as stream:
            workbook = load_workbook(stream, data_only=False)
            try:
                self.assertEqual(workbook.sheetnames, ["导入预览", "完整批准资产", "预检摘要", "预检问题"])
                self.assertEqual(workbook["导入预览"].max_row, 3)
            finally:
                workbook.close()
        self.assertEqual(list(self.directory.glob(".*.tmp")), [])
        self.assertEqual(
            (
                Asset.objects.count(),
                AssetImportBatch.objects.count(),
                AssetImportIssue.objects.count(),
            ),
            before,
        )

    def test_blocked_command_installs_report_then_returns_nonzero(self):
        pristine = self.pristine.read_bytes()
        self.reviewed.write_bytes(reviewed_copy(pristine))

        with self.assertNumQueries(0), self.assertRaisesRegex(
            CommandError,
            f"Preflight blocked; report created: {self.output.resolve()}",
        ):
            call_command(
                "build_reviewed_asset_import_preview",
                str(self.pristine),
                str(self.reviewed),
                str(self.output),
            )

        with self.output.open("rb") as stream:
            workbook = load_workbook(stream, data_only=False)
            try:
                self.assertEqual(workbook["导入预览"].max_row, 1)
                self.assertGreater(workbook["预检问题"].max_row, 1)
            finally:
                workbook.close()
        self.assertEqual(list(self.directory.glob(".*.tmp")), [])

    def test_missing_or_unsafe_input_creates_no_output(self):
        valid_pristine = self.pristine.read_bytes()
        valid_reviewed = self.reviewed.read_bytes()
        cases = (
            ("missing pristine", None, valid_reviewed),
            ("missing reviewed", valid_pristine, None),
            ("unsafe pristine", with_macro_marker(valid_pristine), valid_reviewed),
            ("unsafe reviewed", valid_pristine, with_macro_marker(valid_reviewed)),
        )
        for index, (name, pristine_content, reviewed_content) in enumerate(cases):
            with self.subTest(name=name):
                pristine_path = self.directory / f"pristine-{index}.xlsx"
                reviewed_path = self.directory / f"reviewed-{index}.xlsx"
                output_path = self.directory / f"output-{index}.xlsx"
                if pristine_content is not None:
                    pristine_path.write_bytes(pristine_content)
                if reviewed_content is not None:
                    reviewed_path.write_bytes(reviewed_content)
                with self.assertRaises(CommandError):
                    call_command(
                        "build_reviewed_asset_import_preview",
                        str(pristine_path),
                        str(reviewed_path),
                        str(output_path),
                    )
                self.assertFalse(output_path.exists())

    def test_existing_output_and_competing_install_are_preserved(self):
        self.output.write_bytes(b"existing output")
        with self.assertRaisesRegex(CommandError, "already exists"):
            call_command(
                "build_reviewed_asset_import_preview",
                str(self.pristine),
                str(self.reviewed),
                str(self.output),
            )
        self.assertEqual(self.output.read_bytes(), b"existing output")

        self.output.unlink()
        real_link = output_module.os.link

        def install_after_competing_writer(temporary_path, output_path):
            self.output.write_bytes(b"competing completed output")
            real_link(temporary_path, output_path)

        with patch.object(output_module.os, "link", install_after_competing_writer):
            with self.assertRaisesRegex(CommandError, "already exists"):
                call_command(
                    "build_reviewed_asset_import_preview",
                    str(self.pristine),
                    str(self.reviewed),
                    str(self.output),
                )
        self.assertEqual(self.output.read_bytes(), b"competing completed output")
        self.assertEqual(list(self.directory.glob(".*.tmp")), [])

    def test_partial_write_cleanup_removes_only_owned_temporary_file(self):
        unrelated = self.directory / ".unrelated.tmp"
        unrelated.write_bytes(b"preserve")

        with failing_output_writes():
            with self.assertRaisesRegex(CommandError, "disk write failed"):
                call_command(
                    "build_reviewed_asset_import_preview",
                    str(self.pristine),
                    str(self.reviewed),
                    str(self.output),
                )

        self.assertFalse(self.output.exists())
        self.assertEqual(unrelated.read_bytes(), b"preserve")
        self.assertEqual(list(self.directory.glob(f".{self.output.name}.*.tmp")), [])

    def test_unreadable_input_and_output_directory_fail_without_database_writes(self):
        before = (
            Asset.objects.count(),
            AssetImportBatch.objects.count(),
            AssetImportIssue.objects.count(),
        )
        with patch.object(Path, "open", side_effect=PermissionError("source denied")):
            with self.assertRaisesRegex(CommandError, "source denied"):
                call_command(
                    "build_reviewed_asset_import_preview",
                    str(self.pristine),
                    str(self.reviewed),
                    str(self.output),
                )
        self.assertFalse(self.output.exists())

        missing_parent_output = self.directory / "missing" / "preview.xlsx"
        with self.assertRaises(CommandError):
            call_command(
                "build_reviewed_asset_import_preview",
                str(self.pristine),
                str(self.reviewed),
                str(missing_parent_output),
            )
        self.assertFalse(missing_parent_output.exists())
        self.assertEqual(
            (
                Asset.objects.count(),
                AssetImportBatch.objects.count(),
                AssetImportIssue.objects.count(),
            ),
            before,
        )
