from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from apps.assets.management.private_outputs import (
    prepare_private_output_path,
    write_exclusive_private_output,
)
from apps.assets.services.controlled_asset_import_plan import (
    parse_controlled_asset_import_manifest,
    plan_controlled_asset_import,
    serialize_controlled_asset_import_plan,
)
from apps.assets.services.imports import InvalidWorkbook
from apps.assets.services.reviewed_asset_preflight import (
    preflight_reviewed_asset_workbook,
)


class Command(BaseCommand):
    help = "Build a read-only controlled plan for a reviewed asset workbook pair."

    def add_arguments(self, parser):
        parser.add_argument("pristine")
        parser.add_argument("reviewed")
        parser.add_argument("manifest")
        parser.add_argument("plan")

    def handle(self, *args, **options):
        pristine = Path(options["pristine"]).resolve()
        reviewed = Path(options["reviewed"]).resolve()
        manifest_path = Path(options["manifest"]).resolve()
        try:
            output = prepare_private_output_path(options["plan"])
        except (OSError, ValueError) as error:
            raise CommandError("Plan output location is not allowed.") from error

        for label, path in (
            ("Pristine", pristine),
            ("Reviewed", reviewed),
            ("Manifest", manifest_path),
        ):
            if not path.is_file():
                raise CommandError(f"{label} input must be a readable regular file.")

        try:
            manifest = parse_controlled_asset_import_manifest(manifest_path.read_bytes())
            with pristine.open("rb") as pristine_file, reviewed.open("rb") as reviewed_file:
                preflight = preflight_reviewed_asset_workbook(
                    pristine_file,
                    reviewed_file,
                    pristine_filename=pristine.name,
                    reviewed_filename=reviewed.name,
                )
            plan = plan_controlled_asset_import(preflight, manifest, using="default")
            content = serialize_controlled_asset_import_plan(plan)
        except (OSError, InvalidWorkbook, ValidationError, DatabaseError) as error:
            raise CommandError("Cannot build controlled import plan.") from error

        try:
            write_exclusive_private_output(output, content)
        except FileExistsError as error:
            raise CommandError("Plan output already exists.") from error
        except OSError as error:
            raise CommandError("Cannot write plan output.") from error

        state = "executable" if plan.executable else "blocked"
        self.stdout.write(f"Created controlled asset import plan: {output}")
        self.stdout.write(f"State: {state}")
        self.stdout.write(f"Digest: {plan.canonical_plan_digest}")
        self.stdout.write(f"Artifact tag: {plan.artifact_authentication_tag}")
        self.stdout.write(f"Approvals: {len(plan.rows)}")
        if plan.conflicts:
            self.stdout.write(
                "Conflicts: " + ",".join(conflict.code for conflict in plan.conflicts)
            )
            raise CommandError("Controlled import plan blocked; artifact created.")
