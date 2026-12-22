from dataclasses import replace
from importlib.util import find_spec

from django.test import SimpleTestCase


class DocumentInputTests(SimpleTestCase):
    def test_envelope_and_empty_rows(self):
        self.assertIsNotNone(find_spec("apps.maintenance.document_input"))
        from ..document_input import prepare_documents
        from .document_fixtures import doc01

        candidate = doc01()
        for bad in (None, {}, replace(candidate, rows=None), replace(candidate, rows=iter(())),
                    replace(candidate, rows=set())):
            with self.assertRaises(TypeError):
                prepare_documents(bad)
        empty = prepare_documents(replace(candidate, rows=[]))
        self.assertTrue(empty.header.valid)
        self.assertEqual(empty.rows, ())
        for field in ("ref", "version", "source"):
            data = prepare_documents(replace(candidate, **{field: " "}))
            self.assertFalse(data.header.valid)
            self.assertEqual(len(data.rows), 2)
            self.assertEqual([(i.position, i.field) for i in data.issues], [(None, field)])

    def test_positions_and_all_bad_fields(self):
        from ..document_input import prepare_documents
        from .document_fixtures import doc01

        candidate = doc01()
        first = candidate.rows[0]
        mixed = prepare_documents(replace(candidate, rows=[first, {}, first]))
        self.assertEqual([(r.position, r.number) for r in mixed.rows], [(1, 21), (2, None), (3, 21)])
        self.assertEqual(mixed.rows[1].issues[0].field, "row")
        data = prepare_documents(replace(candidate, rows=[replace(first, kind=3, number=True,
            manufacturer=" ", evidence="", models=[" X ", " ", "X"])]))
        bad, = data.rows
        self.assertEqual((bad.located, bad.valid, bad.members_valid), (True, False, False))
        self.assertEqual({i.field for i in bad.issues}, {"kind", "number", "evidence", "manufacturer", "models"})
        self.assertIsNone(bad.number)
        self.assertEqual(bad.models, ("X", None, "X"))
        self.assertEqual(bad.raw.models, (" X ", " ", "X"))
        self.assertEqual({i.member for i in bad.issues if i.field == "models"}, {1, 2, 3})
        for models in ("XYZ", [], [9], ["x\0"]):
            self.assertFalse(prepare_documents(replace(candidate, rows=[replace(first, models=models)])).rows[0].valid)
        row = prepare_documents(replace(candidate, rows=[replace(first, models=["X", " X "],
                                number=-1, summary="", source_ref=7, sheet="\0")])).rows[0]
        self.assertTrue(row.valid and row.members_valid)
        self.assertEqual({i.field for i in row.issues}, {"models", "number", "summary", "source_ref", "sheet"})


    def test_freeze_before_input_mutation(self):
        from ..document_input import prepare_documents
        from .document_fixtures import doc01

        class Unsafe:
            def __deepcopy__(self, memo):
                raise AssertionError("unexpected deepcopy")

            def __str__(self):
                raise AssertionError("unexpected string conversion")

        member = Unsafe()
        nested = [member]
        candidate = doc01()
        models = [" X-01 ", "X/Y, Z"]
        rows = [replace(candidate.rows[0], models=models, page=" 012 ", evidence="=原文",
                        number=10**5000, summary=nested)]
        data = prepare_documents(replace(candidate, rows=rows, source=member))
        rows.clear()
        nested.clear()
        models.clear()
        row, = data.rows
        self.assertEqual((row.raw.page, row.page, row.models), (" 012 ", "012", ("X-01", "X/Y, Z")))
        self.assertEqual(row.raw.models, (" X-01 ", "X/Y, Z"))
        self.assertEqual(row.evidence, "=原文")
        self.assertEqual(row.number, 10**5000)
        self.assertEqual(row.raw.summary, (data.header.raw.source,))
        self.assertEqual(data.header.raw.source.type_name, "Unsafe")
        self.assertTrue(all(i.reason and i.advice for i in data.issues))

    def test_shared_subtrees_are_frozen_once_and_cycles_are_bounded(self):
        from dataclasses import asdict
        from ..document_input import prepare_documents
        from .document_fixtures import doc01

        candidate = doc01()
        leaf = ["文本"]
        leaf.append(leaf)
        subtree = leaf
        for _ in range(7):
            subtree = [subtree, subtree]
        bad = replace(candidate.rows[0], summary=subtree)
        row, = prepare_documents(replace(candidate, rows=[bad])).rows
        frozen = row.raw.summary
        for _ in range(7):
            self.assertIs(frozen[0], frozen[1])
            frozen = frozen[0]
        leaf.clear()
        self.assertEqual(frozen[0], "文本")
        self.assertEqual(frozen[1].type_name, "list")
        self.assertEqual(asdict(row)["issues"][0]["field"], "summary")

    def test_unavailable_type_name_is_detached_without_caller_hooks(self):
        from copy import deepcopy
        from dataclasses import asdict
        from ..document_input import prepare_documents
        from .document_fixtures import doc01

        class Name(str):
            def __str__(self):
                raise AssertionError("unexpected caller conversion")

            def __deepcopy__(self, memo):
                raise AssertionError("unexpected caller copy")

        class Bad:
            pass

        name = Name("Bad")
        name.notes = []
        Bad.__name__ = name
        candidate = doc01()
        row = replace(candidate.rows[0], summary=Bad())
        data = prepare_documents(replace(candidate, rows=[row]))
        name.notes.append("changed")
        marker = data.rows[0].raw.summary
        self.assertIs(type(marker.type_name), str)
        self.assertEqual(marker.type_name, "Bad")
        self.assertEqual(asdict(deepcopy(data))["rows"][0]["raw"]["summary"], {"type_name": "Bad"})

    def test_untraversable_raw_sequences_keep_fields_and_member_positions(self):
        from copy import deepcopy
        from dataclasses import asdict
        from ..document_input import Unavailable, prepare_documents
        from .document_fixtures import doc01

        deep = shared = ["文本"]
        for _ in range(600):
            deep = [deep]
        for _ in range(30):
            shared = [shared, shared]
        candidate = doc01()
        models = [str(i) for i in range(10000)] + [deep, shared, "X"]
        bad = replace(candidate.rows[0], summary=deep, sheet=shared, models=models)
        data = prepare_documents(replace(candidate, rows=[bad]))
        row, = data.rows
        self.assertIs(type(row.raw.summary), Unavailable)
        self.assertIs(type(row.raw.sheet), Unavailable)
        self.assertEqual(row.models, (*models[:10000], None, None, "X"))
        self.assertEqual({(i.position, i.field, i.member) for i in row.issues},
                         {(1, "summary", None), (1, "sheet", None), (1, "models", 10001), (1, "models", 10002)})
        self.assertIs(type(row.raw.models[-3]), Unavailable)
        self.assertIs(type(row.raw.models[-2]), Unavailable)
        self.assertEqual(asdict(deepcopy(data))["rows"][0]["raw"]["models"][-3:],
                         ({"type_name": "list"}, {"type_name": "list"}, "X"))
