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
from apps.assets.tests.test_source_preflight import source_workbook_bytes


@contextmanager
def failing_output_writes():
    real_open = Path.open

    class FailingWriter:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.stream.close()

        def write(self, content):
            self.stream.write(content[:2])
            self.stream.flush()
            raise OSError("disk write failed")

    def open_stream(path, mode="r", *args, **kwargs):
        stream = real_open(path, mode, *args, **kwargs)
        return FailingWriter(stream) if mode == "xb" else stream

    with patch.object(Path, "open", open_stream):
        yield


class AssetRemediationCommandTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name) / "source.xlsx"
        self.output = Path(directory.name) / "output.xlsx"
        self.source.write_bytes(source_workbook_bytes())

    def test_command_creates_reopenable_workbook_without_database_writes(self):
        stdout = io.StringIO()

        call_command("build_asset_remediation_workbook", str(self.source), str(self.output), stdout=stdout)

        self.assertIn(f"Created remediation workbook: {self.output.resolve()}", stdout.getvalue())
        with self.output.open("rb") as stream:
            workbook = load_workbook(stream)
            try:
                self.assertEqual(workbook.sheetnames, ["说明与摘要", "资产确认", "重复冲突明细"])
            finally:
                workbook.close()
        self.assertEqual(Asset.objects.count(), 0)
        self.assertEqual(AssetImportBatch.objects.count(), 0)
        self.assertEqual(AssetImportIssue.objects.count(), 0)

    def test_command_refuses_to_overwrite_existing_output(self):
        self.output.write_bytes(b"preserve existing output")

        with self.assertRaisesRegex(CommandError, "already exists"):
            call_command("build_asset_remediation_workbook", str(self.source), str(self.output))

        self.assertEqual(self.output.read_bytes(), b"preserve existing output")

    def test_command_missing_source_creates_no_output(self):
        self.source.unlink()

        with self.assertRaises(CommandError):
            call_command("build_asset_remediation_workbook", str(self.source), str(self.output))

        self.assertFalse(self.output.exists())

    def test_command_removes_partial_output_when_write_fails(self):
        with failing_output_writes():
            with self.assertRaisesRegex(CommandError, "disk write failed"):
                call_command("build_asset_remediation_workbook", str(self.source), str(self.output))

        self.assertFalse(self.output.exists())

    def test_command_preserves_replacement_created_after_partial_output_cleanup(self):
        real_unlink = Path.unlink
        replacement_created = False

        def unlink_and_replace(path, *args, **kwargs):
            nonlocal replacement_created
            real_unlink(path, *args, **kwargs)
            if not replacement_created:
                self.output.write_bytes(b"another writer's replacement")
                replacement_created = True

        with failing_output_writes():
            with patch.object(Path, "unlink", unlink_and_replace):
                with self.assertRaisesRegex(CommandError, "disk write failed"):
                    call_command("build_asset_remediation_workbook", str(self.source), str(self.output))

        self.assertTrue(self.output.exists())
        self.assertEqual(self.output.read_bytes(), b"another writer's replacement")

    def test_command_invalid_workbook_creates_no_output(self):
        self.source.write_bytes(b"invalid workbook")

        with self.assertRaises(CommandError):
            call_command("build_asset_remediation_workbook", str(self.source), str(self.output))

        self.assertFalse(self.output.exists())

    def test_command_directory_source_creates_no_output(self):
        with self.assertRaises(CommandError):
            call_command("build_asset_remediation_workbook", str(self.source.parent), str(self.output))

        self.assertFalse(self.output.exists())

    def test_command_unreadable_source_creates_no_output(self):
        with patch.object(Path, "open", side_effect=PermissionError("source denied")):
            with self.assertRaisesRegex(CommandError, "source denied"):
                call_command("build_asset_remediation_workbook", str(self.source), str(self.output))

        self.assertFalse(self.output.exists())

    def test_exclusive_writer_removes_its_partial_file_on_write_error(self):
        from apps.assets.management.commands.build_asset_remediation_workbook import _write_exclusive_output

        # Keep exclusive creation and partial bytes real; inject a disk-write error.
        with failing_output_writes():
            with self.assertRaisesRegex(OSError, "disk write failed"):
                _write_exclusive_output(self.output, b"content")

        self.assertFalse(self.output.exists())

    def test_failed_creation_does_not_remove_a_file_it_did_not_create(self):
        from apps.assets.management.commands.build_asset_remediation_workbook import _write_exclusive_output

        self.output.write_bytes(b"another writer's file")
        with patch.object(Path, "open", side_effect=PermissionError("output denied")):
            with self.assertRaisesRegex(CommandError, "output denied"):
                _write_exclusive_output(self.output, b"content")

        self.assertEqual(self.output.read_bytes(), b"another writer's file")
