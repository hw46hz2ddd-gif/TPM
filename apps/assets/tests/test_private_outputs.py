import os
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase
from django.conf import settings

from apps.assets.management import private_outputs
from apps.assets.management.private_outputs import (
    prepare_private_output_path,
    write_exclusive_private_output,
)


class PrivateOutputTests(SimpleTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.output = self.directory / "plan.json"

    def test_writes_exact_bytes_with_restrictive_mode_and_no_temporary_file(self):
        observed_modes = []
        real_link = private_outputs.os.link

        def inspect_then_link(source, destination):
            observed_modes.append(stat.S_IMODE(Path(source).stat().st_mode))
            real_link(source, destination)

        with patch.object(private_outputs.os, "link", inspect_then_link):
            write_exclusive_private_output(self.output, b'{"ok":true}\n')

        self.assertEqual(self.output.read_bytes(), b'{"ok":true}\n')
        self.assertEqual(stat.S_IMODE(self.output.stat().st_mode), 0o600)
        self.assertEqual(observed_modes, [0o600])
        self.assertEqual(list(self.directory.glob(".plan.json.*.tmp")), [])

    def test_rejects_missing_parent_and_preserves_existing_destination(self):
        missing = self.directory / "missing" / "plan.json"
        with self.assertRaises(OSError):
            write_exclusive_private_output(missing, b"new")
        self.assertFalse(missing.exists())

        self.output.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            write_exclusive_private_output(self.output, b"replacement")
        self.assertEqual(self.output.read_bytes(), b"existing")

    def test_competing_installation_wins_without_being_removed(self):
        real_link = private_outputs.os.link

        def competing_link(source, destination):
            self.output.write_bytes(b"competitor")
            real_link(source, destination)

        with patch.object(private_outputs.os, "link", competing_link):
            with self.assertRaises(FileExistsError):
                write_exclusive_private_output(self.output, b"ours")

        self.assertEqual(self.output.read_bytes(), b"competitor")
        self.assertEqual(list(self.directory.glob(".plan.json.*.tmp")), [])

    def test_interrupted_write_removes_only_owned_temporary_file(self):
        unrelated = self.directory / ".unrelated.tmp"
        unrelated.write_bytes(b"preserve")
        real_temporary_file = private_outputs.NamedTemporaryFile

        class FailingWriter:
            def __init__(self, stream):
                self.stream = stream
                self.name = stream.name

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.stream.close()

            def __getattr__(self, name):
                return getattr(self.stream, name)

            def write(self, content):
                self.stream.write(content[:2])
                self.stream.flush()
                raise OSError("disk write failed")

        def open_failing(*args, **kwargs):
            return FailingWriter(real_temporary_file(*args, **kwargs))

        with patch.object(private_outputs, "NamedTemporaryFile", open_failing):
            with self.assertRaisesRegex(OSError, "disk write failed"):
                write_exclusive_private_output(self.output, b"payload")

        self.assertFalse(self.output.exists())
        self.assertEqual(unrelated.read_bytes(), b"preserve")
        self.assertEqual(list(self.directory.glob(".plan.json.*.tmp")), [])

    def test_output_path_keeps_final_symlink_and_rejects_git_visible_checkout_path(self):
        target = self.directory / "missing-target.json"
        self.output.symlink_to(target)

        prepared = prepare_private_output_path(self.output)

        self.assertEqual(prepared, self.output.parent.resolve() / self.output.name)
        with self.assertRaises(FileExistsError):
            write_exclusive_private_output(prepared, b"payload")
        self.assertFalse(target.exists())

        with self.assertRaises(ValueError):
            prepare_private_output_path(settings.BASE_DIR / "visible-plan.json")
