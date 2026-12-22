from dataclasses import replace
from importlib.util import find_spec
from itertools import permutations

from django.test import SimpleTestCase

from ..document_input import prepare_documents
from .document_fixtures import doc01


class PageTests(SimpleTestCase):
    def row(self, **changes):
        return replace(doc01().rows[0], **changes)

    def catalog(self, *rows, **header):
        self.assertIsNotNone(find_spec("apps.maintenance.document_pages"))
        from ..document_pages import analyze_pages

        return analyze_pages(prepare_documents(replace(doc01(), rows=rows, **header)))

    def test_three_kinds_inside_outside(self):
        for kind, inside, outside in (
            ("complete", "yes", "no"), ("partial", "yes", "unknown"), ("exclude", "no", "unknown"),
        ):
            c = self.catalog(self.row(kind=kind))
            from ..document_pages import claims

            self.assertEqual([claims(c.data, c.pages[0].groups[0], m).state for m in ("X", "Z")],
                             [inside, outside])
        for rows, expected in (
            ([self.row(), self.row(models=["X", "Z"])], ("yes", "conflict", "conflict", "no")),
            ([self.row(kind="partial"), self.row(kind="partial", models=["Y", "Z"]),
              self.row(kind="exclude", models=["W"])], ("yes", "yes", "yes", "no")),
        ):
            c = self.catalog(*rows)
            self.assertEqual(tuple(claims(c.data, c.pages[0].groups[0], m).state for m in "XYZW"), expected)
        self.assertEqual(claims(c.data, c.pages[0].groups[0], "Q").silent, (1, 2, 3))


    def test_sources_are_not_votes(self):
        for other, duplicate, alternative in (
            (self.row(models=["Y", "X"], number=99, summary="摘要"), True, False),
            (self.row(evidence="另一原文"), False, True),
            (self.row(sheet="另一表"), False, True),
            (self.row(source_ref="另一来源"), False, True),
            (self.row(source_ref=" "), False, False),
            (self.row(sheet=" "), False, False),
        ):
            group = self.catalog(self.row(), other).pages[0].groups[0]
            self.assertEqual(group.duplicates, ((1, 2),) if duplicate else ())
            self.assertEqual(group.alternatives, ((1, 2),) if alternative else ())
        for makers, expected in (((None,), 1), (("甲", None), 2), ((None, None), 2), (("甲", "乙"), 2)):
            page = self.catalog(*(self.row(manufacturer=m) for m in makers)).pages[0]
            self.assertEqual((len(page.groups), page.ambiguous), (expected, expected > 1))

    def test_f2_bad_member_is_not_a_set(self):
        good = self.row(models=("X", "Z"))
        broken = self.row(models=("X", " ", "Z"))
        c = self.catalog(good, broken)
        from ..document_pages import claims

        g = c.pages[0].groups[0]
        self.assertEqual((g.duplicates, g.alternatives), ((), ()))
        self.assertEqual(c.data.rows[1].raw.models, ("X", " ", "Z"))
        self.assertEqual(claims(c.data, g, "Y").no, (1,))
        fixed = self.catalog(good, good)
        self.assertEqual(fixed.pages[0].groups[0].duplicates, ((1, 2),))
        self.assertEqual((c.quality.invalid, c.counts.duplicates, fixed.counts.duplicates), (1, 0, 1))
        self.assertEqual(claims(fixed.data, fixed.pages[0].groups[0], "Y").no, (1, 2))

    def test_f1_all_orders_keep_each_claim(self):
        from ..document_pages import claims

        rows = [self.row(number=n, kind=k, models=m) for n, k, m in (
            (21, "complete", ("X", "Y")), (22, "complete", ("Y", "X")),
            (23, "partial", ("Z",)), (24, "exclude", ("Z",)),
            (25, "partial", ("X", "W")), (26, "partial", ("Y", "W")),
        )]
        for size in (4, 6):
            normalized = set()
            for order in permutations(rows[:size]):
                c = self.catalog(*order)
                g = c.pages[0].groups[0]
                self.assertEqual((c.counts.duplicates, c.counts.conflict_pages), (1, 1))

                def numbers(positions):
                    return tuple(sorted(c.data.rows[p - 1].number for p in positions))

                by_model = {m: claims(c.data, g, m) for m in "XYZW"}
                self.assertEqual(tuple(by_model[m].state for m in "XYZ"), ("yes", "yes", "conflict"))
                z = by_model["Z"]
                self.assertEqual((numbers(z.yes), numbers(z.no)), ((23,), (21, 22, 24)))
                self.assertEqual([numbers(p) for p in g.duplicates], [(21, 22)])
                conflicts = {v.model: v.evidence for v in g.conflicts}
                self.assertEqual(conflicts, {m: v for m, v in by_model.items() if v.state == "conflict"})
                if size == 6:
                    w = by_model["W"]
                    self.assertEqual((numbers(w.yes), numbers(w.no)), ((25, 26), (21, 22)))
                    self.assertIn(("W", "yes", (25, 26)), [
                        (o.model, o.direction, numbers(o.positions)) for o in g.overlaps
                    ])
                normalized.add(tuple((m, v.state, numbers(v.yes), numbers(v.no), numbers(v.silent))
                                     for m, v in by_model.items()))
            self.assertEqual(len(normalized), 1)

    def test_prefix_counts_and_quality_include_damaged_rows(self):
        rows = [self.row(), self.row(), self.row(kind="exclude"),
                self.row(manufacturer="乙"), self.row(manufacturer="乙", kind="exclude"),
                self.row(document="E", revision=" ", summary=" "), self.row(revision="V2", page=" ")]
        c = self.catalog(*rows, version=" ")
        self.assertTrue(hasattr(c, "quality"))
        q, n = c.quality, c.counts
        self.assertEqual(q.total, q.located + q.unlocated)
        self.assertEqual(q.total, q.valid + q.invalid)
        self.assertEqual((q.total, q.located, q.invalid, q.auxiliary, q.affected), (7, 5, 2, 1, 7))
        self.assertEqual((n.files, n.versions, n.pages, n.duplicates), (2, 2, 1, 1))
        self.assertEqual((n.conflict_pages, n.ambiguous_pages), (1, 1))
        for code, positions in (("duplicate", {1, 2}), ("ambiguous", set(range(1, 6))),
                                ("conflict", set(range(1, 6)))):
            self.assertEqual({i.position for i in c.notices if i.code == code}, positions)
        self.assertEqual(c.file_positions("D"), (1, 2, 3, 4, 5, 7))
        self.assertEqual(c.version_positions("D", "V2"), (7,))
        self.assertIs(c.page_for(("D", "V", "1")), c.pages[0])
        self.assertIsNone(c.page_for(("D", "V", "01")))
