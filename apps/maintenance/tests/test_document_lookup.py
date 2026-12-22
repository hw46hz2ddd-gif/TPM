from dataclasses import replace
from importlib.util import find_spec

from django.test import SimpleTestCase

from ..document_input import prepare_documents
from ..document_pages import analyze_pages
from .document_fixtures import doc01

KEY = ("D", "V2", "12")
BASE = replace(doc01().rows[0], revision="V2", page="12")


def catalog(*rows):
    return analyze_pages(prepare_documents(replace(doc01(), rows=rows)))


class LookupTests(SimpleTestCase):
    def test_joint_key_and_literal_model(self):
        self.assertIsNotNone(find_spec("apps.maintenance.document_lookup"))
        from ..document_lookup import assess_model, locate

        rows = (replace(BASE, document="E"), replace(BASE, revision="V1"),
                replace(BASE, page="18"), replace(BASE, kind="partial", models=["X-01"]))
        for count, missing in enumerate(("document", "revision", "page", None), 1):
            data = catalog(*rows[:count])
            location = locate(data, (" D ", " V2 ", " 12 "))
            self.assertEqual(location.missing, missing)
        self.assertEqual(location.page.groups[0].positions, (4,))
        self.assertEqual(location.related, (2, 3))
        self.assertEqual(assess_model(data, location, " X-01 ").state, "yes")
        for model in ("x-01", "X01", "X-1", "X -01", "Ｘ-01", "X系列"):
            self.assertEqual(assess_model(data, location, model).state, "unknown")
        for field, variants in (
            (0, ("d", "Ｄ", "D.pdf")), (1, ("v2", "V 2", "V02")),
            (2, ("012", "第12页", "10-15", "3-12", "IV", "A-5")),
        ):
            for value in variants:
                with self.subTest(field=field, value=value):
                    key = list(KEY)
                    key[field] = value
                    self.assertIsNone(locate(data, tuple(key)).page)
                    row = replace(BASE, **{("document", "revision", "page")[field]: value})
                    self.assertIsNotNone(locate(catalog(row), tuple(key)).page)

    def check_rows(self, *rows, model="X"):
        from ..document_lookup import assess_model, locate

        data = catalog(*rows)
        location = locate(data, KEY)
        return location, assess_model(data, location, model)

    def test_only_possible_rows_can_interfere(self):
        bad = replace(BASE, kind="exclude", models=["X"], evidence=None, number=22)
        elsewhere = replace(bad, page="18", number=23)
        other_file = replace(bad, document="E", number=24)
        partial_key = replace(bad, evidence="排除 X", page=None, number=25)
        for row, state in ((bad, "affected"), (elsewhere, "yes"), (other_file, "yes"),
                           (partial_key, "affected"), (replace(bad, evidence="排除 X"), "conflict"),
                           (replace(BASE, source_ref=7), "yes")):
            with self.subTest(row=row):
                _, side = self.check_rows(BASE, row)
                self.assertEqual(side.state, state)
        rows = (BASE, bad, elsewhere, other_file, partial_key)
        location, side = self.check_rows(*rows)
        self.assertEqual(location.possible, (5,))
        self.assertEqual(side.groups[0].yes, (1,))
        self.assertEqual(tuple(rows[p - 1].number for p in side.affected), (22, 25))
        _, conflicting = self.check_rows(*rows, replace(bad, evidence="排除 X"))
        self.assertEqual(conflicting.state, "conflict")
        self.assertEqual(conflicting.affected, (2, 5))
        nowhere, absent = self.check_rows(replace(BASE, document=None, revision=None, page=None))
        self.assertEqual((nowhere.possible, absent.state), ((), "absent"))
        possible, uncertain = self.check_rows(replace(BASE, document=None, revision=None))
        self.assertEqual((possible.page, possible.possible, uncertain.state), (None, (1,), "affected"))

    def test_f2_complete_list_cannot_disprove_y_until_repaired(self):
        base = replace(BASE, models=["X"])
        broken = replace(base, models=["X", 7])
        _, before = self.check_rows(base, broken, model="Y")
        _, after = self.check_rows(base, replace(broken, models=["X"]), model="Y")
        self.assertEqual((before.state, after.state), ("affected", "no"))
        self.assertEqual((before.groups[0].no, before.affected), ((1,), (2,)))
        for kind, models, state in (("partial", ["Y"], "yes"), ("exclude", ["Y"], "yes"),
                                    ("partial", ["Y", 7], "affected"), ("other", ["Y"], "affected"),
                                    ("exclude", [], "affected"), ("complete", ["Y"], "affected")):
            _, side = self.check_rows(BASE, replace(BASE, kind=kind, models=models, evidence=None))
            self.assertEqual(side.state, state)

    def test_f3_identity_is_independent_of_model_claims(self):
        second = replace(BASE, manufacturer="乙公司", kind="partial", models=["Y"], page=None)
        uncertain, missing_page = self.check_rows(BASE, second)
        same_maker, same_side = self.check_rows(BASE, replace(second, manufacturer=BASE.manufacturer))
        self.assertEqual((uncertain.identity_risk, same_maker.identity_risk), ((2,), ()))
        self.assertEqual((same_side.state, same_side.affected), ("yes", ()))
        counts = []
        states = []
        for page in (None, "12", "18"):
            row = replace(second, page=page)
            counts.append(catalog(BASE, row).counts.ambiguous_pages)
            states.append(self.check_rows(BASE, row)[1].state)
        self.assertEqual(states, ["affected", "ambiguous", "yes"])
        self.assertEqual(counts, [0, 1, 0])
        self.assertEqual(missing_page.affected, ())
        _, both = self.check_rows(BASE, replace(second, page="12", models=["X"]))
        self.assertEqual((both.state, [g.state for g in both.groups]), ("ambiguous", ["yes", "yes"]))
        for maker in (None, "甲 公司", "甲", "甲公司 "):
            location, _ = self.check_rows(BASE, replace(second, manufacturer=maker))
            self.assertEqual(location.identity_risk, () if maker == "甲公司 " else (2,))
        unnamed, _ = self.check_rows(replace(BASE, manufacturer=None), replace(second, manufacturer=None))
        self.assertEqual(unnamed.identity_risk, (2,))
