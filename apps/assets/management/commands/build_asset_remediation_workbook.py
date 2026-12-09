import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from django.core.management.base import BaseCommand, CommandError

from apps.assets.services.imports import InvalidWorkbook
from apps.assets.services.source_remediation import build_source_asset_remediation_workbook


def _write_exclusive_output(path: Path, content: bytes) -> None:
    try:
        stream = NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False,
        )
    except OSError as error:
        raise CommandError(f"Cannot create output {path}: {error}") from error
    temporary_path = Path(stream.name)
    try:
        with stream:
            stream.write(content)
        # A hard link installs the complete workbook atomically and fails if
        # another writer already owns the destination. Never unlink that path.
        os.link(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


class Command(BaseCommand):
    help = "Build an asset remediation workbook for review without importing assets."

    def add_arguments(self, parser):
        parser.add_argument("source")
        parser.add_argument("output")

    def handle(self, *args, **options):
        try:
            source = Path(options["source"]).resolve()
            output = Path(options["output"]).resolve()
            if not source.is_file():
                raise CommandError(f"Source must be a readable regular file: {source}")
            with source.open("rb") as uploaded_file:
                content = build_source_asset_remediation_workbook(
                    uploaded_file, filename=source.name,
                )
        except (OSError, InvalidWorkbook) as error:
            raise CommandError(f"Cannot read source workbook: {error}") from error

        try:
            _write_exclusive_output(output, content)
        except FileExistsError as error:
            raise CommandError(f"Output already exists: {output}") from error
        except OSError as error:
            # The exclusive writer owns cleanup of the file it created.
            raise CommandError(f"Cannot write output {output}: {error}") from error

        self.stdout.write(f"Created remediation workbook: {output}")
