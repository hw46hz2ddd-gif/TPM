from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.assets.management.private_outputs import write_exclusive_private_output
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
        output = Path(options["plan"]).resolve()

        for label, path in (
            ("Pristine", pristine),
            ("Reviewed", reviewed),
            ("Manifest", manifest_path),
        ):
            if not path.is_file():
                raise CommandError(f"{label} input must be a readable regular file: {path}")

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
        except (OSError, InvalidWorkbook, ValidationError) as error:
            raise CommandError(f"Cannot build controlled import plan: {error}") from error

        try:
            write_exclusive_private_output(output, content)
        except FileExistsError as error:
            raise CommandError(f"Plan output already exists: {output}") from error
        except OSError as error:
            raise CommandError(f"Cannot write plan output {output}: {error}") from error

        state = "executable" if plan.executable else "blocked"
        self.stdout.write(f"Created controlled asset import plan: {output}")
        self.stdout.write(f"State: {state}")
        self.stdout.write(f"Digest: {plan.canonical_plan_digest}")
        self.stdout.write(f"Approvals: {len(plan.rows)}")
        if plan.conflicts:
            self.stdout.write(
                "Conflicts: " + ",".join(conflict.code for conflict in plan.conflicts)
            )
            raise CommandError(f"Controlled import plan blocked; artifact created: {output}")
