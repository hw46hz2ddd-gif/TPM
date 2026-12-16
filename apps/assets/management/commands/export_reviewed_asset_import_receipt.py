from pathlib import Path
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from apps.assets.management.private_outputs import (
    prepare_private_output_path,
    write_exclusive_private_output,
)
from apps.assets.services.controlled_asset_import_receipt import (
    ControlledAssetImportReceiptError,
    build_controlled_asset_import_receipt,
)


class Command(BaseCommand):
    help = "Export a canonical receipt for one committed controlled asset import."

    def add_arguments(self, parser):
        parser.add_argument("run_uuid")
        parser.add_argument("output")

    def handle(self, *args, **options):
        try:
            run_id = UUID(options["run_uuid"])
        except (TypeError, ValueError) as error:
            raise CommandError("Run UUID is invalid") from error
        try:
            output = prepare_private_output_path(options["output"])
        except (OSError, ValueError) as error:
            raise CommandError("Receipt output location is not allowed.") from error
        try:
            content = build_controlled_asset_import_receipt(run_id, using="default")
        except ControlledAssetImportReceiptError as error:
            raise CommandError("Cannot export controlled import receipt.") from error
        except DatabaseError as error:
            raise CommandError("Cannot export controlled import receipt.") from error

        try:
            write_exclusive_private_output(output, content)
        except FileExistsError as error:
            raise CommandError("Receipt output already exists.") from error
        except OSError as error:
            raise CommandError("Cannot write receipt output.") from error
        self.stdout.write(f"Exported controlled import receipt: {output}")
        self.stdout.write(f"Run: {run_id}")
