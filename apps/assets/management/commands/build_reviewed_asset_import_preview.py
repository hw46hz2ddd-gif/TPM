from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.assets.management.workbook_outputs import write_exclusive_output
from apps.assets.services.imports import InvalidWorkbook
from apps.assets.services.reviewed_asset_preflight import preflight_reviewed_asset_workbook
from apps.assets.services.reviewed_asset_preview import build_reviewed_asset_import_preview


class Command(BaseCommand):
    help = "Validate a reviewed remediation workbook and build a read-only import preview."

    def add_arguments(self, parser):
        parser.add_argument("pristine")
        parser.add_argument("reviewed")
        parser.add_argument("output")

    def handle(self, *args, **options):
        pristine = Path(options["pristine"]).resolve()
        reviewed = Path(options["reviewed"]).resolve()
        output = Path(options["output"]).resolve()
        try:
            for label, path in (("Pristine", pristine), ("Reviewed", reviewed)):
                if not path.is_file():
                    raise CommandError(f"{label} input must be a readable regular file: {path}")
            with pristine.open("rb") as pristine_file, reviewed.open("rb") as reviewed_file:
                result = preflight_reviewed_asset_workbook(
                    pristine_file,
                    reviewed_file,
                    pristine_filename=pristine.name,
                    reviewed_filename=reviewed.name,
                )
            content = build_reviewed_asset_import_preview(result)
        except (OSError, InvalidWorkbook) as error:
            raise CommandError(f"Cannot read reviewed workbook pair: {error}") from error

        try:
            write_exclusive_output(output, content)
        except FileExistsError as error:
            raise CommandError(f"Output already exists: {output}") from error
        except OSError as error:
            raise CommandError(f"Cannot write output {output}: {error}") from error

        if not result.ready_for_import_preview:
            raise CommandError(f"Preflight blocked; report created: {output}")
        self.stdout.write(f"Created import preview: {output}")
