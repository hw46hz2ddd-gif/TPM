from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from apps.assets.services.controlled_asset_import_apply import (
    ControlledAssetImportError,
    apply_controlled_asset_import,
)
from apps.assets.services.controlled_asset_import_plan import (
    parse_controlled_asset_import_manifest,
    parse_controlled_asset_import_plan,
)
from apps.assets.services.imports import InvalidWorkbook
from apps.assets.services.reviewed_asset_preflight import (
    preflight_reviewed_asset_workbook,
)


class Command(BaseCommand):
    help = "Apply one explicitly confirmed controlled reviewed-asset import plan."

    def add_arguments(self, parser):
        parser.add_argument("pristine")
        parser.add_argument("reviewed")
        parser.add_argument("manifest")
        parser.add_argument("plan")
        parser.add_argument("--confirm-plan-digest", required=True)
        parser.add_argument("--confirm-artifact-tag", required=True)
        parser.add_argument("--authorization-reference", required=True)
        parser.add_argument("--backup-reference", required=True)
        parser.add_argument("--software-revision", required=True)

    def handle(self, *args, **options):
        pristine = Path(options["pristine"]).resolve()
        reviewed = Path(options["reviewed"]).resolve()
        manifest_path = Path(options["manifest"]).resolve()
        plan_path = Path(options["plan"]).resolve()
        for label, path in (
            ("Pristine", pristine),
            ("Reviewed", reviewed),
            ("Manifest", manifest_path),
            ("Plan", plan_path),
        ):
            if not path.is_file():
                raise CommandError(f"{label} input must be a readable regular file.")

        for option_name in (
            "authorization_reference",
            "backup_reference",
            "software_revision",
        ):
            value = options[option_name]
            if not isinstance(value, str) or not value.strip():
                raise CommandError(f"{option_name.replace('_', '-')} cannot be blank")

        try:
            manifest = parse_controlled_asset_import_manifest(manifest_path.read_bytes())
            plan = parse_controlled_asset_import_plan(plan_path.read_bytes())
            if not plan.executable or plan.conflicts:
                raise CommandError("Controlled import plan is blocked and cannot be applied")
            with pristine.open("rb") as pristine_file, reviewed.open("rb") as reviewed_file:
                preflight = preflight_reviewed_asset_workbook(
                    pristine_file,
                    reviewed_file,
                    pristine_filename=pristine.name,
                    reviewed_filename=reviewed.name,
                )
        except CommandError:
            raise
        except (OSError, InvalidWorkbook, ValidationError, DatabaseError) as error:
            raise CommandError("Cannot validate controlled import inputs.") from error

        try:
            run = apply_controlled_asset_import(
                preflight=preflight,
                manifest=manifest,
                supplied_plan=plan,
                confirmed_plan_digest=options["confirm_plan_digest"],
                confirmed_artifact_authentication_tag=options[
                    "confirm_artifact_tag"
                ],
                authorization_reference=options["authorization_reference"],
                backup_reference=options["backup_reference"],
                software_revision=options["software_revision"],
                using="default",
            )
        except ControlledAssetImportError as error:
            raise CommandError(
                f"Controlled import failed [{error.code}]: {error}"
            ) from error
        except (DatabaseError, ValidationError) as error:
            raise CommandError("Controlled import failed [database_error].") from error

        self.stdout.write(f"Committed controlled import run: {run.id}")
        self.stdout.write(f"Digest: {run.plan_digest}")
        self.stdout.write(f"Assets created: {run.created_asset_count}")
        self.stdout.write(f"Snapshots created: {run.created_snapshot_count}")
