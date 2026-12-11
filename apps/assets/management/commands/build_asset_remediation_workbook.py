from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.assets.management.workbook_outputs import write_exclusive_output
from apps.assets.services.imports import InvalidWorkbook
from apps.assets.services.source_remediation import build_source_asset_remediation_workbook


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
            write_exclusive_output(output, content)
        except FileExistsError as error:
            raise CommandError(f"Output already exists: {output}") from error
        except OSError as error:
            # The exclusive writer owns cleanup of the file it created.
            raise CommandError(f"Cannot write output {output}: {error}") from error

        self.stdout.write(f"Created remediation workbook: {output}")
