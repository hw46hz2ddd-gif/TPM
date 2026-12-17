from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from hashlib import sha256
from io import BytesIO

from django.test import SimpleTestCase
from openpyxl import Workbook

from apps.maintenance import template_validation as v
from apps.maintenance.checklist_catalog import preflight_checklist_catalog


def catalog_bytes(*, daily_id="001", description="清洁", omit_other=False) -> bytes:
    workbook = Workbook(write_only=True)
    for cadence, row in (
        ("Daily", (daily_id, description, "Operator")),
        ("Weekly", ("Straße", "紧固", "Maintenance")),
        ("Monthly", ("M-1", "润滑", "Maintenance")),
        ("Other", ("O-1", "观察", "Operator")),
    ):
        if omit_other and cadence == "Other":
            continue
        sheet = workbook.create_sheet(f"Checklist - {cadence}")
        sheet.append(("Task ID", "Task Description\nCN", "Responsible"))
        sheet.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


class CatalogSourceTests(SimpleTestCase):
    def test_identity_uses_file_bytes_and_server_rules(self):
        data = catalog_bytes()
        a = v._read_catalog(data, filename="a.xlsx")
        self.assertEqual(a.identity, v.CatalogIdentity(sha256(data).hexdigest(), "checklist-catalog-v1"))
        self.assertEqual(a, v._read_catalog(data, filename="b.xlsx"))
        b = v._read_catalog(catalog_bytes(description="复查"), filename="a.xlsx")
        self.assertNotEqual(a.identity, b.identity)
        self.assertEqual(b.items[0].description_cn, "复查")

    def test_invalid_catalog_has_no_partial_items(self):
        for data in (catalog_bytes(description="=1"), catalog_bytes(omit_other=True),
                     catalog_bytes(daily_id=" STRASSE ")):
            raw = preflight_checklist_catalog(BytesIO(data), filename="a.xlsx")
            self.assertTrue(raw.items)
            result = v._read_catalog(data, filename="a.xlsx")
            self.assertIsInstance(result, v.ValidationFailure)
            self.assertFalse(hasattr(result, "items"))
            self.assertEqual([(x.code, x.sheet_name, x.row_number, x.field, x.reason) for x in result.issues],
                             [("catalog", x.sheet_name, x.row_number, x.field_name, x.reason) for x in raw.issues])

    def test_read_errors_are_diagnostics(self):
        for data, name in ((b"broken", "a.xlsx"), (catalog_bytes(), "a.xlsm")):
            failure = v._read_catalog(data, filename=name)
            self.assertEqual([(x.code, x.field) for x in failure.issues], [("workbook", "file")])
            self.assertTrue(failure.issues[0].reason)

    def test_mutable_input_cannot_split_digest_and_preflight(self):
        failure = v._read_catalog(bytearray(catalog_bytes()), filename="a.xlsx")
        self.assertEqual([(i.code, i.field) for i in failure.issues], [("workbook", "file")])


def reviews(key: v.CatalogIdentity, round_no: int = 1) -> tuple[v.ReviewEvidence, v.ReviewEvidence]:
    return (
        v.ReviewEvidence("engineering", key, round_no, True, "E-1"),
        v.ReviewEvidence("business", key, round_no, True, "B-1"),
    )


class ReviewEvidenceTests(SimpleTestCase):
    def setUp(self):
        self.key = v.CatalogIdentity("a" * 64, "checklist-catalog-v1")

    def fields(self, e, b):
        return [i.field for i in v._review_issues(self.key, engineering=e, business=b)]

    def test_two_matching_decisions_and_resubmission(self):
        e, b = reviews(self.key)
        self.assertEqual(v._review_issues(self.key, engineering=e, business=b), ())
        second_e, second_b = reviews(self.key, 2)
        self.assertEqual(v._review_issues(self.key, engineering=second_e, business=second_b), ())
        self.assertEqual(self.fields(None, None), ["engineering", "business"])
        self.assertEqual(self.fields(e, None), ["business"])
        self.assertEqual(self.fields(None, b), ["engineering"])
        self.assertEqual(self.fields(replace(e, passed=False), replace(b, reference="")),
                         ["engineering.passed", "business.reference"])
        self.assertEqual(self.fields(e, e), ["business.stage"])
        self.assertEqual(self.fields(b, e), ["engineering.stage", "business.stage"])
        self.assertEqual(self.fields(second_e, b), ["review.round_no"])

    def test_rejects_each_invalid_decision_on_either_side(self):
        e, b = reviews(self.key)
        for field, bad in (("passed", False), ("passed", 1), ("reference", " \t"),
                           ("reference", None), ("round_no", 0), ("round_no", True),
                           ("round_no", -1), ("round_no", 1.0),
                           ("identity", replace(self.key, sha256="b" * 64)),
                           ("identity", replace(self.key, parser_version="old"))):
            with self.subTest(field=field, value=bad):
                self.assertEqual(self.fields(replace(e, **{field: bad}), b), [f"engineering.{field}"])
                self.assertEqual(self.fields(e, replace(b, **{field: bad})), [f"business.{field}"])


class TemplateValidationTests(SimpleTestCase):
    def setUp(self):
        self.data = catalog_bytes()
        self.key = v.CatalogIdentity(sha256(self.data).hexdigest(), "checklist-catalog-v1")
        self.e, self.b = reviews(self.key)

    def check(self, *ids: str):
        return v.validate_template(
            self.data,
            filename="a.xlsx",
            engineering=self.e,
            business=self.b,
            references=tuple(v.TemplateReference(self.key, task_id) for task_id in ids),
        )

    def test_preserves_order_display_values_and_immutable_source(self):
        result = self.check(" STRASSE ", "001")
        self.assertIsInstance(result, v.TemplateSelection)
        self.assertEqual(result.identity, self.key)
        self.assertIsInstance(result.items, tuple)
        self.assertEqual([(i.task_id, i.description_cn, i.responsible.value, i.cadence.value,
                           i.sheet_name, i.source_row_number) for i in result.items],
                         [("Straße", "紧固", "maintenance", "weekly", "Checklist - Weekly", 2),
                          ("001", "清洁", "operator", "daily", "Checklist - Daily", 2)])
        self.assertEqual(result, self.check("strasse", "001"))
        with self.assertRaises(FrozenInstanceError):
            result.items[0].task_id = "changed"
        with self.assertRaises(FrozenInstanceError):
            result.items = ()

    def test_no_partial_selection_and_stable_positions(self):
        self.assertEqual([(i.code, i.field) for i in self.check().issues], [("empty", "references")])
        ids = ("Straße", " STRASSE ", " ", "1", "001", 1, None)
        error = self.check(*ids)
        self.assertIsInstance(error, v.ValidationFailure)
        self.assertFalse(hasattr(error, "items"))
        self.assertEqual(error, self.check(*ids))
        self.assertTrue(all(i.reason.strip() for i in error.issues))
        self.assertIn("references[0]", error.issues[0].reason)
        self.assertEqual([(i.code, i.field) for i in error.issues],
                         [("duplicate", "references[1].task_id"), ("blank", "references[2].task_id"),
                          ("unknown", "references[3].task_id"), ("invalid", "references[5].task_id"),
                          ("invalid", "references[6].task_id")])

    def test_empty_iterator_cannot_produce_an_empty_selection(self):
        result = v.validate_template(
            self.data, filename="a.xlsx", engineering=self.e, business=self.b, references=iter(()),
        )
        self.assertIsInstance(result, v.ValidationFailure)
        self.assertEqual([(i.code, i.field) for i in result.issues], [("empty", "references")])

    def test_reference_must_use_this_exact_version(self):
        for old in (replace(self.key, parser_version="old"), replace(self.key, sha256="0" * 64)):
            refs = (v.TemplateReference(self.key, "001"), v.TemplateReference(old, "M-1"),
                    v.TemplateReference(self.key, "M-1"))
            error = v.validate_template(self.data, filename="a.xlsx", engineering=self.e,
                                        business=self.b, references=refs)
            self.assertEqual([(i.code, i.field) for i in error.issues], [("version", "references[1].identity")])
            self.assertFalse(hasattr(error, "items"))

    def test_earliest_failed_stage_stops_selection(self):
        self.assertEqual(self.check("M-1", "O-1").items[1].cadence.value, "other")
        self.data = catalog_bytes(description="复查")
        self.assertEqual([i.field for i in self.check("unknown").issues],
                         ["engineering.identity", "business.identity"])
        self.data = catalog_bytes(omit_other=True)
        self.assertEqual([i.code for i in self.check("001").issues], ["catalog"])

    def test_valid_preflight_alone_cannot_select_items(self):
        self.e = self.b = None
        result = self.check("001")
        self.assertEqual([(i.code, i.field) for i in result.issues],
                         [("review", "engineering"), ("review", "business")])
        self.assertFalse(hasattr(result, "items"))
