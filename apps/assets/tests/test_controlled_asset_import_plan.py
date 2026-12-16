import copy
import hashlib
import hmac
import json
import uuid
from dataclasses import replace
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.conf import settings
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from apps.assets.models import Asset, AssetApprovalImportRun, AssetApprovalSnapshot
from apps.assets.services.asset_approval_evidence import (
    APPROVAL_HEADERS_V1,
    serialize_approved_values,
)
from apps.assets.services.controlled_asset_import_plan import (
    CONTROLLED_ASSET_IMPORT_NAMESPACE,
    ControlledAssetImportManifest,
    assemble_controlled_asset_import_plan,
    build_controlled_asset_import_payload,
    parse_controlled_asset_import_manifest,
    parse_controlled_asset_import_plan,
    plan_controlled_asset_import,
    serialize_controlled_asset_import_plan,
)
from apps.assets.services.reviewed_asset_preflight import (
    ReviewedAssetApproval,
    ReviewedAssetIssue,
    ReviewedAssetPreflight,
)


def manifest_dict(**overrides):
    value = {
        "schema_version": 1,
        "pristine_sha256": "a" * 64,
        "reviewed_sha256": "b" * 64,
        "approval_count": 2,
        "duplicate_group_count": 1,
        "criticality_counts": {"A": 1, "B": 1, "C": 0},
        "blank_parent_count": 2,
        "blank_serial_count": 1,
        "environment_id": "factory-production",
        "database_name": "tpm",
    }
    value.update(overrides)
    return value


def canonical_bytes(value):
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")


def plan_dict(**overrides):
    ordered_id_digest = hashlib.sha256(b"[]").hexdigest()
    payload = {
        "schema_version": 1,
        "manifest": manifest_dict(),
        "rows": [],
        "ordered_asset_id_digest": ordered_id_digest,
    }
    value = {
        **payload,
        "asset_count_before": 0,
        "snapshot_count_before": 0,
        "conflicts": [],
        "canonical_plan_digest": hashlib.sha256(canonical_bytes(payload)).hexdigest(),
        "executable": True,
    }
    value["artifact_authentication_tag"] = hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        canonical_bytes(value),
        hashlib.sha256,
    ).hexdigest()
    value.update(overrides)
    return value


def approval(asset_code, **overrides):
    values = {
        "row_number": 2,
        "normalized_id": asset_code.strip().casefold(),
        "source_row_numbers": (2,),
        "is_duplicate": False,
        "asset_code": asset_code,
        "parent_asset_code": "",
        "name": f"{asset_code.strip()} name",
        "model": "Model-1",
        "manufacturer": "Factory Works",
        "serial_number": "SN-1",
        "commissioning_value": Decimal("2020.500"),
        "commissioning_year": 2020,
        "criticality": "A",
        "owner_name": "Li Wei",
        "location": "Room 1",
        "description": "Cooling pump",
        "model_mark": "Mark-1",
        "production_line": "Line A",
        "process": "Cooling",
        "review_note": "Reviewed",
    }
    values.update(overrides)
    values["raw_approval_values"] = (
        values["asset_code"],
        values["parent_asset_code"],
        values["name"],
        values["model"],
        values["manufacturer"],
        values["serial_number"],
        values["commissioning_value"],
        values["criticality"],
        values["owner_name"],
        values["location"],
        values["description"],
        values["model_mark"],
        values["production_line"],
        values["process"],
        values["review_note"],
    )
    return ReviewedAssetApproval(**values)


def preflight(*approvals):
    return ReviewedAssetPreflight(
        pristine_sha256="a" * 64,
        reviewed_sha256="b" * 64,
        approvals=tuple(approvals),
        issues=(),
        accepted_exceptions=(),
        source_row_count=len(approvals),
        duplicate_group_count=sum(item.is_duplicate for item in approvals),
        criticality_counts=tuple(
            (key, sum(item.criticality == key for item in approvals))
            for key in ("A", "B", "C")
        ),
        blank_parent_count=sum(not item.parent_asset_code for item in approvals),
        blank_serial_count=sum(not item.serial_number for item in approvals),
    )


def manifest_for(result):
    return ControlledAssetImportManifest(
        schema_version=1,
        pristine_sha256=result.pristine_sha256,
        reviewed_sha256=result.reviewed_sha256,
        approval_count=len(result.approvals),
        duplicate_group_count=result.duplicate_group_count,
        criticality_counts=result.criticality_counts,
        blank_parent_count=result.blank_parent_count,
        blank_serial_count=result.blank_serial_count,
        environment_id="factory-production",
        database_name="tpm",
    )


class ControlledAssetImportArtifactTests(SimpleTestCase):
    def test_plan_row_approval_evidence_is_deeply_immutable(self):
        result = preflight(approval("Pump"))
        manifest = manifest_for(result)

        row = build_controlled_asset_import_payload(result, manifest)[0]

        with self.assertRaises(TypeError):
            row.approved_values["values"][0]["value"] = "Tampered"

    def test_manifest_parser_accepts_only_exact_version_one_shape(self):
        manifest = parse_controlled_asset_import_manifest(
            canonical_bytes(manifest_dict())
        )

        self.assertEqual(manifest.schema_version, 1)
        self.assertEqual(manifest.pristine_sha256, "a" * 64)
        self.assertEqual(manifest.reviewed_sha256, "b" * 64)
        self.assertEqual(manifest.approval_count, 2)
        self.assertEqual(manifest.criticality_counts, (("A", 1), ("B", 1), ("C", 0)))
        self.assertEqual(manifest.environment_id, "factory-production")
        self.assertEqual(manifest.database_name, "tpm")

    def test_manifest_and_plan_parsers_reject_noncanonical_shapes(self):
        manifest_cases = []

        missing = manifest_dict()
        missing.pop("database_name")
        manifest_cases.append(canonical_bytes(missing))

        extra = manifest_dict(unexpected=True)
        manifest_cases.append(canonical_bytes(extra))
        manifest_cases.extend(
            (
                canonical_bytes(manifest_dict(schema_version=True)),
                canonical_bytes(manifest_dict(approval_count=-1)),
                canonical_bytes(manifest_dict(pristine_sha256="A" * 64)),
                canonical_bytes(manifest_dict(reviewed_sha256="b" * 63)),
                canonical_bytes(manifest_dict(environment_id="  ")),
                canonical_bytes(manifest_dict(database_name=" tpm")),
                b'{"schema_version":1,"schema_version":1}',
                b"\xff",
                canonical_bytes(manifest_dict()) + b" trailing",
                canonical_bytes(manifest_dict())[:-1]
                + b',"blank_serial_count":NaN}',
            )
        )

        for content in manifest_cases:
            with self.subTest(kind="manifest", content=content[:80]):
                with self.assertRaises(ValidationError):
                    parse_controlled_asset_import_manifest(content)

        plan_cases = []
        extra_plan = plan_dict()
        extra_plan["unexpected"] = True
        plan_cases.append(extra_plan)
        plan_cases.append(plan_dict(asset_count_before=True))
        plan_cases.append(plan_dict(canonical_plan_digest="A" * 64))
        plan_cases.append(plan_dict(executable=1))
        plan_cases.append(plan_dict(rows={}))
        bad_conflict = plan_dict(conflicts=[{"code": "blocked", "message": "x", "extra": 1}])
        plan_cases.append(bad_conflict)
        tampered = plan_dict()
        tampered["manifest"] = copy.deepcopy(tampered["manifest"])
        tampered["manifest"]["database_name"] = "other"
        plan_cases.append(tampered)

        for value in plan_cases:
            with self.subTest(kind="plan", keys=tuple(value)):
                with self.assertRaises(ValidationError):
                    parse_controlled_asset_import_plan(canonical_bytes(value))


class ControlledAssetImportPayloadTests(SimpleTestCase):
    def test_payload_maps_every_asset_and_snapshot_value(self):
        parent = approval(" Parent ", source_row_numbers=(2, 3), is_duplicate=True)
        child = approval(
            "Child",
            row_number=4,
            source_row_numbers=(4,),
            parent_asset_code="PARENT",
            name="Child pump",
            model="C-2",
            manufacturer="Child Works",
            serial_number="",
            commissioning_value=Decimal("2024.250"),
            commissioning_year=2024,
            criticality="B",
            owner_name="Wang",
            location="Room 2",
            description="Child description",
            model_mark="Child mark",
            production_line="Line B",
            process="Assembly",
            review_note="Child reviewed",
        )
        result = preflight(child, parent)

        rows = build_controlled_asset_import_payload(result, manifest_for(result))

        self.assertEqual([row.asset_code_key for row in rows], ["parent", "child"])
        parent_row, child_row = rows
        expected_parent_id = uuid.uuid5(
            CONTROLLED_ASSET_IMPORT_NAMESPACE,
            f"v1:{'b' * 64}:parent",
        )
        expected_child_id = uuid.uuid5(
            CONTROLLED_ASSET_IMPORT_NAMESPACE,
            f"v1:{'b' * 64}:child",
        )
        self.assertEqual(parent_row.asset_id, expected_parent_id)
        self.assertEqual(child_row.asset_id, expected_child_id)
        self.assertEqual(child_row.parent_id, expected_parent_id)
        self.assertEqual(child_row.asset_code, "Child")
        self.assertEqual(child_row.name, "Child pump")
        self.assertEqual(child_row.model, "C-2")
        self.assertEqual(child_row.manufacturer, "Child Works")
        self.assertEqual(child_row.serial_number, "")
        self.assertEqual(child_row.commissioning_value, "2024.25")
        self.assertEqual(child_row.commissioning_year, 2024)
        self.assertEqual(child_row.criticality, "B")
        self.assertEqual(child_row.owner_name, "Wang")
        self.assertEqual(child_row.location, "Room 2")
        self.assertEqual(child_row.description, "Child description")
        self.assertEqual(child_row.model_mark, "Child mark")
        self.assertEqual(child_row.production_line, "Line B")
        self.assertEqual(child_row.process, "Assembly")
        self.assertEqual(child_row.snapshot_schema_version, 1)
        self.assertEqual(child_row.review_row_number, 4)
        self.assertEqual(child_row.source_row_numbers, (4,))
        self.assertFalse(child_row.was_duplicate)
        self.assertEqual(child_row.review_note, "Child reviewed")
        self.assertEqual(
            child_row.approved_values["values"][6],
            {"type": "decimal", "value": "2024.250"},
        )
        self.assertEqual(
            child_row.approved_values["values"][14],
            {"type": "string", "value": "Child reviewed"},
        )

    def test_payload_is_stable_across_input_order_and_rejects_bad_parent_graphs(self):
        parent = approval("Parent")
        child = approval("Child", parent_asset_code="parent", row_number=3)
        first = preflight(child, parent)
        second = preflight(parent, child)

        self.assertEqual(
            build_controlled_asset_import_payload(first, manifest_for(first)),
            build_controlled_asset_import_payload(second, manifest_for(second)),
        )

        invalid_sets = (
            (approval("Pump"), approval(" PUMP ", row_number=3)),
            (approval("Child", parent_asset_code="missing"),),
            (approval("Self", parent_asset_code="self"),),
            (
                approval("A", parent_asset_code="b"),
                approval("B", parent_asset_code="c", row_number=3),
                approval("C", parent_asset_code="a", row_number=4),
            ),
        )
        for approvals in invalid_sets:
            result = preflight(*approvals)
            with self.subTest(ids=[item.asset_code for item in approvals]):
                with self.assertRaises(ValidationError):
                    build_controlled_asset_import_payload(result, manifest_for(result))

        collision = preflight(approval("One"), approval("Two", row_number=3))
        with patch(
            "apps.assets.services.controlled_asset_import_plan.uuid.uuid5",
            return_value=uuid.UUID("11111111-1111-5111-8111-111111111111"),
        ), self.assertRaises(ValidationError):
            build_controlled_asset_import_payload(collision, manifest_for(collision))

    def test_payload_uses_reviewed_identity_and_rejects_inconsistent_evidence(self):
        item = replace(approval("Pump"), normalized_id="source-id")
        result = preflight(item)

        rows = build_controlled_asset_import_payload(result, manifest_for(result))
        self.assertEqual(rows[0].asset_code_key, "pump")

        raw_values = list(item.raw_approval_values)
        raw_values[0] = "Different"
        inconsistent = replace(item, raw_approval_values=tuple(raw_values))
        with self.assertRaises(ValidationError):
            build_controlled_asset_import_payload(
                preflight(inconsistent), manifest_for(preflight(inconsistent))
            )

    def test_payload_rejects_fields_that_cannot_be_saved(self):
        item = approval("Pump", serial_number="S" * 256, model_mark="M" * 256)
        result = preflight(item)

        with self.assertRaises(ValidationError):
            build_controlled_asset_import_payload(result, manifest_for(result))


class ControlledAssetImportPlanDigestTests(SimpleTestCase):
    def test_plan_digest_is_stable_and_pins_every_content_field(self):
        parent = approval("Parent")
        child = approval("Child", parent_asset_code="parent", row_number=3)
        first = preflight(child, parent)
        second = preflight(parent, child)
        first_manifest = manifest_for(first)
        second_manifest = manifest_for(second)
        first_rows = build_controlled_asset_import_payload(first, first_manifest)
        second_rows = build_controlled_asset_import_payload(second, second_manifest)

        first_plan = assemble_controlled_asset_import_plan(
            first_manifest,
            first_rows,
            asset_count_before=4,
            snapshot_count_before=2,
        )
        second_plan = assemble_controlled_asset_import_plan(
            second_manifest,
            second_rows,
            asset_count_before=99,
            snapshot_count_before=88,
        )

        self.assertEqual(first_plan.canonical_plan_digest, second_plan.canonical_plan_digest)
        self.assertEqual(first_plan.ordered_asset_id_digest, second_plan.ordered_asset_id_digest)
        self.assertEqual(parse_controlled_asset_import_plan(
            serialize_controlled_asset_import_plan(first_plan)
        ), first_plan)

        changed_evidence = copy.deepcopy(first_rows[0].approved_values)
        changed_evidence["values"][2] = {"type": "string", "value": "Changed"}
        changed_rows = (
            (replace(first_rows[0], name="Changed"), first_rows[1]),
            (replace(first_rows[0], approved_values=changed_evidence), first_rows[1]),
            (replace(first_rows[0], reviewed_sha256="c" * 64), first_rows[1]),
        )
        for rows in changed_rows:
            with self.subTest(rows=rows):
                changed = assemble_controlled_asset_import_plan(
                    first_manifest,
                    rows,
                    asset_count_before=4,
                    snapshot_count_before=2,
                )
                self.assertNotEqual(
                    changed.canonical_plan_digest,
                    first_plan.canonical_plan_digest,
                )

        for manifest_change in (
            replace(first_manifest, approval_count=3),
            replace(first_manifest, reviewed_sha256="c" * 64),
            replace(first_manifest, environment_id="factory-dr"),
            replace(first_manifest, database_name="tpm_other"),
        ):
            with self.subTest(manifest=manifest_change):
                changed = assemble_controlled_asset_import_plan(
                    manifest_change,
                    first_rows,
                    asset_count_before=4,
                    snapshot_count_before=2,
                )
                self.assertNotEqual(
                    changed.canonical_plan_digest,
                    first_plan.canonical_plan_digest,
                )

    def test_plan_parser_rejects_tampered_nonempty_rows(self):
        result = preflight(approval("Pump"))
        manifest = manifest_for(result)
        plan = assemble_controlled_asset_import_plan(
            manifest,
            build_controlled_asset_import_payload(result, manifest),
            asset_count_before=0,
            snapshot_count_before=0,
        )
        value = json.loads(serialize_controlled_asset_import_plan(plan))
        value["rows"][0]["name"] = "Tampered"

        with self.assertRaises(ValidationError):
            parse_controlled_asset_import_plan(canonical_bytes(value))


def create_asset(asset_code, *, asset_id=None):
    values = {
        "asset_code": asset_code,
        "name": f"{asset_code} name",
        "model": "Model-1",
        "location": "Room 1",
        "commissioning_year": 2020,
        "owner_name": "Li Wei",
    }
    if asset_id is not None:
        values["id"] = asset_id
    return Asset.objects.create(**values)


def create_snapshot(asset, *, pristine="e" * 64, reviewed="f" * 64):
    values = [None] * len(APPROVAL_HEADERS_V1)
    values[0] = asset.asset_code
    return AssetApprovalSnapshot.objects.create(
        asset=asset,
        schema_version=1,
        pristine_sha256=pristine,
        reviewed_sha256=reviewed,
        review_row_number=2,
        source_row_numbers=[2],
        was_duplicate=False,
        approved_values=serialize_approved_values(tuple(values)),
        review_note="",
    )


def create_import_run(plan, **overrides):
    values = {
        "schema_version": 1,
        "plan_digest": plan.canonical_plan_digest,
        "pristine_sha256": plan.manifest.pristine_sha256,
        "reviewed_sha256": plan.manifest.reviewed_sha256,
        "approval_schema_version": 1,
        "authorization_reference": "CHG-1",
        "backup_reference": "BACKUP-1",
        "software_revision": "revision-1",
        "environment_id": plan.manifest.environment_id,
        "database_name": plan.manifest.database_name,
        "asset_count_before": 0,
        "asset_count_after": plan.manifest.approval_count,
        "snapshot_count_before": 0,
        "snapshot_count_after": plan.manifest.approval_count,
        "created_asset_count": plan.manifest.approval_count,
        "created_snapshot_count": plan.manifest.approval_count,
        "approval_count": plan.manifest.approval_count,
        "duplicate_group_count": plan.manifest.duplicate_group_count,
        "criticality_a_count": dict(plan.manifest.criticality_counts)["A"],
        "criticality_b_count": dict(plan.manifest.criticality_counts)["B"],
        "criticality_c_count": dict(plan.manifest.criticality_counts)["C"],
        "blank_parent_count": plan.manifest.blank_parent_count,
        "blank_serial_count": plan.manifest.blank_serial_count,
        "ordered_asset_id_digest": plan.ordered_asset_id_digest,
    }
    values.update(overrides)
    return AssetApprovalImportRun.objects.create(**values)


@override_settings(TPM_ENVIRONMENT_ID="factory-production")
class ControlledAssetImportDatabasePlanTests(TestCase):
    def test_manifest_hash_mismatch_still_reports_actual_workbook_replay_conflicts(self):
        result = preflight(approval("Pump"))
        actual_manifest = manifest_for(result)
        actual_plan = assemble_controlled_asset_import_plan(
            actual_manifest,
            build_controlled_asset_import_payload(result, actual_manifest),
            asset_count_before=0,
            snapshot_count_before=0,
        )
        create_import_run(actual_plan)
        snapshot_asset = create_asset("Snapshot-Pump")
        create_snapshot(
            snapshot_asset,
            pristine=result.pristine_sha256,
            reviewed=result.reviewed_sha256,
        )
        mismatched_manifest = replace(
            actual_manifest,
            pristine_sha256="c" * 64,
            reviewed_sha256="d" * 64,
        )

        plan = plan_controlled_asset_import(result, mismatched_manifest)

        codes = [conflict.code for conflict in plan.conflicts]
        self.assertIn("manifest_mismatch", codes)
        self.assertIn("prior_hash_pair", codes)
        self.assertIn("prior_snapshot", codes)

    def test_invalid_payload_still_reports_independent_asset_conflicts(self):
        invalid = approval("Invalid", criticality="X")
        valid = approval("Pump", row_number=3)
        result = preflight(invalid, valid)
        manifest = manifest_for(result)
        create_asset("PUMP")
        invalid_id = uuid.uuid5(
            CONTROLLED_ASSET_IMPORT_NAMESPACE,
            f"v1:{result.reviewed_sha256}:invalid",
        )
        create_asset("Different-Code", asset_id=invalid_id)

        plan = plan_controlled_asset_import(result, manifest)

        codes = [conflict.code for conflict in plan.conflicts]
        self.assertIn("preflight_blocked", codes)
        self.assertIn("asset_id_overlap", codes)
        self.assertIn("asset_uuid_overlap", codes)

    def test_planner_collects_all_preflight_manifest_and_environment_mismatches(self):
        result = preflight(approval("Secret-Pump"))
        result = replace(
            result,
            issues=(
                ReviewedAssetIssue(
                    row_number=2,
                    asset_id="Secret-Pump",
                    field_name="批准_设备名称",
                    original_value="Sensitive Name",
                    reason="需要审核。",
                ),
            ),
        )
        manifest = replace(
            manifest_for(result),
            pristine_sha256="c" * 64,
            reviewed_sha256="d" * 64,
            approval_count=2,
            duplicate_group_count=1,
            criticality_counts=(("A", 0), ("B", 2), ("C", 0)),
            blank_parent_count=0,
            blank_serial_count=1,
            environment_id="wrong-environment",
        )

        plan = plan_controlled_asset_import(result, manifest)

        codes = [conflict.code for conflict in plan.conflicts]
        messages = " ".join(conflict.message for conflict in plan.conflicts)
        self.assertIn("preflight_blocked", codes)
        self.assertGreaterEqual(codes.count("manifest_mismatch"), 7)
        self.assertTrue(
            {"database_vendor", "database_name_mismatch"}.intersection(codes)
        )
        self.assertIn("environment_mismatch", codes)
        self.assertNotIn("Secret-Pump", messages)
        self.assertNotIn("Sensitive Name", messages)
        self.assertFalse(plan.executable)

        restored = parse_controlled_asset_import_plan(
            serialize_controlled_asset_import_plan(plan)
        )
        self.assertFalse(restored.executable)
        self.assertEqual(restored.conflicts, plan.conflicts)

    def test_planner_finds_all_database_conflicts_and_allows_unrelated_rows(self):
        result = preflight(approval("Pump"))
        manifest = manifest_for(result)
        unrelated = create_asset("Unrelated")
        create_snapshot(unrelated)

        clean = plan_controlled_asset_import(result, manifest)
        clean_codes = {conflict.code for conflict in clean.conflicts}
        self.assertNotIn("asset_id_overlap", clean_codes)
        self.assertNotIn("asset_uuid_overlap", clean_codes)
        self.assertNotIn("prior_snapshot", clean_codes)
        self.assertEqual(clean.asset_count_before, 1)
        self.assertEqual(clean.snapshot_count_before, 1)

        create_asset(" pump ")
        planned_id = clean.rows[0].asset_id
        create_asset("Different-Code", asset_id=planned_id)
        matching_snapshot_asset = create_asset("Matching-Snapshot")
        create_snapshot(
            matching_snapshot_asset,
            pristine=manifest.pristine_sha256,
            reviewed=manifest.reviewed_sha256,
        )
        create_import_run(clean)

        blocked = plan_controlled_asset_import(result, manifest)
        codes = [conflict.code for conflict in blocked.conflicts]
        self.assertIn("asset_id_overlap", codes)
        self.assertIn("asset_uuid_overlap", codes)
        self.assertIn("prior_plan", codes)
        self.assertIn("prior_hash_pair", codes)
        self.assertIn("prior_snapshot", codes)
        self.assertFalse(blocked.executable)

    def test_planner_performs_reads_without_mutating_database(self):
        result = preflight(approval("Pump"))
        manifest = manifest_for(result)
        before = (
            Asset.objects.count(),
            AssetApprovalSnapshot.objects.count(),
            AssetApprovalImportRun.objects.count(),
        )

        with CaptureQueriesContext(connection) as queries:
            plan_controlled_asset_import(result, manifest)

        self.assertTrue(queries.captured_queries)
        self.assertTrue(
            all(
                item["sql"].lstrip().upper().startswith("SELECT")
                for item in queries.captured_queries
            )
        )
        self.assertEqual(
            (
                Asset.objects.count(),
                AssetApprovalSnapshot.objects.count(),
                AssetApprovalImportRun.objects.count(),
            ),
            before,
        )

    def test_planner_blocks_stale_tampered_blocked_and_wrong_target_artifacts(self):
        result = preflight(approval("Pump"))
        manifest = manifest_for(result)
        first = plan_controlled_asset_import(result, manifest)
        serialized = json.loads(serialize_controlled_asset_import_plan(first))
        serialized["rows"][0]["name"] = "Tampered"
        with self.assertRaises(ValidationError):
            parse_controlled_asset_import_plan(canonical_bytes(serialized))

        overlap = create_asset("PUMP")
        blocked = plan_controlled_asset_import(result, manifest)
        self.assertIn("asset_id_overlap", {item.code for item in blocked.conflicts})
        blocked_artifact = serialize_controlled_asset_import_plan(blocked)
        promoted = json.loads(blocked_artifact)
        promoted["conflicts"] = []
        promoted["executable"] = True
        with self.assertRaises(ValidationError):
            parse_controlled_asset_import_plan(canonical_bytes(promoted))
        overlap.delete()
        fresh = plan_controlled_asset_import(result, manifest)
        self.assertNotIn("asset_id_overlap", {item.code for item in fresh.conflicts})
        self.assertFalse(parse_controlled_asset_import_plan(blocked_artifact).executable)

        wrong_target = plan_controlled_asset_import(
            result,
            replace(manifest, environment_id="factory-dr"),
        )
        self.assertIn(
            "environment_mismatch",
            {item.code for item in wrong_target.conflicts},
        )

    @override_settings(DEBUG=True)
    def test_planner_blocks_debug_mode(self):
        result = preflight(approval("Pump"))

        plan = plan_controlled_asset_import(result, manifest_for(result))

        self.assertIn("debug_enabled", {item.code for item in plan.conflicts})
        self.assertFalse(plan.executable)
