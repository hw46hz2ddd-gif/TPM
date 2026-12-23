from copy import deepcopy
from dataclasses import asdict, replace

from django.db import connection
from django.test import SimpleTestCase

from ..joint_input import prepare_candidates
from .joint_fixtures import candidates


class JointInputTests(SimpleTestCase):
    def test_reject_invalid_envelopes_before_io(self):
        sql = []

        def record(execute, statement, params, many, context):
            sql.append(statement)
            return execute(statement, params, many, context)

        supplied = candidates()
        for kind, candidate in supplied.items():
            invalid = {
                "versions": [candidate, replace(candidate, version="V8")],
                "wrong_container": {},
                "missing_rows": replace(candidate, rows=None),
                "unordered_rows": replace(candidate, rows=set()),
            }
            for reason, value in invalid.items():
                with self.subTest(kind=kind, reason=reason), connection.execute_wrapper(record):
                    with self.assertRaises(TypeError) as error:
                        prepare_candidates(**{**supplied, kind: value})
                    self.assertIs(type(error.exception), TypeError)
                    self.assertEqual(sql, [])

    def test_keep_independent_versions(self):
        supplied = candidates()
        versions = ("V01", "V1", "V1", "V01")
        for (kind, value), version in zip(supplied.items(), versions, strict=True):
            supplied[kind] = replace(value, version=f" {version} ")

        expected = deepcopy(supplied)
        fixed = prepare_candidates(**supplied)
        self.assertEqual(supplied, expected)
        headers = tuple(getattr(fixed, kind).header for kind in expected)
        self.assertEqual(tuple(h.version for h in headers), versions)
        self.assertEqual(tuple(h.source for h in headers), ("人事部门", "生产部门", "设备工程部", "自动化部门"))
        self.assertEqual(tuple(h.ref for h in headers), ("CAL-2027", "ROSTER-01", "DOC-01", "SIG-01"))
        for kind, header in zip(expected, headers, strict=True):
            with self.subTest(kind=kind):
                original = asdict(expected[kind])
                original.pop("rows")
                raw = dict(header.raw) if kind == "signals" else asdict(header.raw)
                self.assertEqual(raw, original)

        del supplied["signals"]
        supplied["calendar"] = replace(supplied["calendar"], version="V2")
        again = prepare_candidates(**supplied)
        self.assertIsNone(again.signals)
        self.assertEqual(again.calendar.header.version, "V2")
        self.assertEqual(fixed.calendar.header.version, "V01")
        self.assertEqual((again.roster, again.documents), (fixed.roster, fixed.documents))

    def test_keep_member_provenance(self):
        supplied = candidates()
        pages = supplied["documents"].rows
        pages.append(replace(pages[0], models=[" Y ", " "], source_ref=" 原件二 "))
        supplied["signals"].rows[0].reference = " 信号原表 "

        expected = deepcopy(supplied)
        fixed = prepare_candidates(**supplied)
        self.assertEqual(supplied, expected)
        first, second = fixed.documents.rows
        self.assertEqual((fixed.documents.header.version, first.revision), ("V2", "V3"))
        self.assertEqual((first.position, second.position, first.number, second.number), (1, 2, 2, 2))
        issue, = fixed.documents.issues
        self.assertEqual((issue.code, issue.position, issue.member), ("invalid_member", 2, 2))
        self.assertEqual(second.models, ("Y", None))
        self.assertEqual(second.source_ref, "原件二")
        signal, = fixed.signals.rows
        self.assertEqual((fixed.signals.header.source, signal.reference, signal.source),
                         ("自动化部门", "信号原表", "T1"))

        for kind, candidate in expected.items():
            with self.subTest(kind=kind):
                rows = getattr(fixed, kind).rows
                self.assertEqual((rows[0].position, rows[0].number), (1, 2))
                for position, (row, original) in enumerate(zip(rows, candidate.rows, strict=True), 1):
                    self.assertEqual(row.position, position)
                    if kind == "signals":
                        self.assertEqual(dict(row.raw), asdict(original))
                    elif kind == "documents":
                        self.assertEqual(row.raw, replace(original, models=tuple(original.models)))
                    else:
                        self.assertEqual(row.raw, original)

    def test_freeze_aliased_rows(self):
        documents = candidates()["documents"]
        page, = documents.rows
        documents.rows.append(page)
        fixed = prepare_candidates(documents=documents)

        page.models[0] = "X"
        documents.rows.clear()
        rows = fixed.documents.rows
        self.assertEqual([(row.position, row.models) for row in rows], [(1, ("Y",)), (2, ("Y",))])
        self.assertEqual([row.raw.models for row in rows], [("Y",), ("Y",)])
