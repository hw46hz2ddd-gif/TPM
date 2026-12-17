from __future__ import annotations

from dataclasses import replace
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
