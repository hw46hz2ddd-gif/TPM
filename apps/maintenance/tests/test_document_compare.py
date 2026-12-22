from dataclasses import replace
from datetime import UTC, datetime
from importlib.util import find_spec
from uuid import UUID

from django.test import SimpleTestCase

from ..activation_items import Gap
from ..document_input import DocumentRow, prepare_documents
from ..document_items import DocumentItem
from ..document_pages import analyze_pages
from .document_fixtures import doc01


def row(models="X", kind="complete", **changes):
    base = DocumentRow("D", "V", "1", kind, tuple(models), "声明" + models, "甲公司")
    return replace(base, **changes)


class ComparisonTests(SimpleTestCase):
    def compare(self, *rows, ledger="X", plan="X", maker="甲公司", page="1", revision="V",
                ref="DOC", reconfirm=False):
        self.assertIsNotNone(find_spec("apps.maintenance.document_compare"))
        from ..document_compare import compare_item
        from ..document_source import Ledger

        source = Ledger(UUID(int=1), "A", "设备", ledger, maker, datetime(2026, 1, 1, tzinfo=UTC))
        values = dict(document="D", revision=revision, page=page, model=plan)
        missing = tuple(k for k, v in values.items() if not v.strip())
        gap = Gap(position=5, task_id="M03", kind="external", code="document", values=tuple(values.items()),
                  status="待核", missing=missing, why="", next_step="", materials="")
        key = ("D", revision, page) if page else None
        item = DocumentItem(gap, (gap,), plan.strip() or None, key, missing, reconfirm)
        return compare_item(item, source, analyze_pages(prepare_documents(replace(doc01(), rows=rows, ref=ref))))

    def test_model_pairs_and_missing_fields(self):
        lines = [self.compare(row(models), plan="Y") for models in ("X", "Y", "XY", "Z")]
        self.assertEqual([(x.ledger_side.state, x.plan_side.state) for x in lines],
                         [("yes", "no"), ("no", "yes"), ("yes", "yes"), ("no", "no")])
        self.assertEqual(lines[2].primary, "different")
        space = self.compare(row(), ledger=" X", plan="X ")
        self.assertEqual((space.relation, space.primary, dict(space.item.gap.values)["model"]), ("same", "match", "X "))
        self.assertEqual(self.compare(row(), ledger="x").relation, "different")
        no_plan = self.compare(row(), plan="")
        self.assertEqual((no_plan.primary, no_plan.ledger_side.state, no_plan.plan_side), ("incomplete", "yes", None))
        blank = self.compare(row(), ledger=" ")
        self.assertEqual((blank.primary, blank.ledger_side, blank.plan_side.state), ("insufficient", None, "yes"))
        missing = self.compare(row(), plan="Y", page="")
        self.assertEqual((missing.location, missing.relation, missing.ledger_side), (None, "different", None))
        both = self.compare(row(), plan="", ledger="")
        self.assertEqual([f.code for f in both.findings], ["incomplete", "insufficient"])

    def test_blocked_evidence_is_not_used(self):
        stale = self.compare(row(), ref="", reconfirm=True, page="")
        self.assertEqual([f.code for f in stale.findings], ["blocked"])
        for line in (self.compare(row(), ref=""), self.compare(row(), reconfirm=True, plan="Y")):
            self.assertEqual((line.primary, line.location, line.relation), ("blocked", None, "unknown"))
            self.assertIsNone(line.plan_side)
            self.assertIsNone(line.ledger_side)

    def test_f4_conflict_follows_the_model(self):
        rows = row(), row("X", "exclude")
        for a, b, states, side in (("X", "Y", ("conflict", "no"), "ledger"),
                                   ("Y", "X", ("no", "conflict"), "plan")):
            line = self.compare(*rows, ledger=a, plan=b)
            self.assertEqual((line.ledger_side.state, line.plan_side.state), states)
            self.assertEqual(line.primary, "conflict")
            self.assertEqual([f.code for f in line.findings], ["conflict", "inapplicable", "different"])
            self.assertEqual((line.findings[0].sides, line.findings[0].positions), ((side,), (1, 2)))
            self.assertEqual(line.findings[1].positions, (1,))

    def test_explicit_exclusion_beats_missing_model(self):
        line = self.compare(row("X", "exclude"), plan="")
        self.assertEqual((line.primary, line.plan_side), ("inapplicable", None))
        self.assertEqual([f.code for f in line.findings], ["inapplicable", "incomplete"])

    def test_f3_no_automatic_manufacturer_selection(self):
        other = row(manufacturer="乙公司")
        two = self.compare(row(), other)
        self.assertEqual((two.makers, two.primary), (("same", "different"), "ambiguous"))
        self.assertEqual([g.state for g in two.ledger_side.groups], ["yes", "yes"])
        self.assertEqual([f.code for f in two.findings], ["ambiguous", "maker"])
        self.assertEqual(self.compare(row(), maker="甲").primary, "maker")
        self.assertEqual(self.compare(row(), maker=" 甲公司 ").makers, ("same",))
        for line in (self.compare(row(), maker=""), self.compare(row(manufacturer=None)),
                     self.compare(row(manufacturer=42))):
            self.assertEqual((line.primary, line.makers), ("match", ("missing",)))
            self.assertIn("missing_maker", [f.code for f in line.findings])
        unnamed = row(manufacturer=None)
        self.assertEqual(self.compare(unnamed, unnamed).primary, "ambiguous")
        conflict = self.compare(row(), other, replace(other, kind="exclude"))
        self.assertEqual([f.code for f in conflict.findings], ["ambiguous", "conflict", "maker"])
        self.assertEqual(conflict.findings[1].positions, (2, 3))

    def test_all_findings_survive_primary_choice(self):
        rows = (row(number=21), row(kind="exclude", number=22), row(number=23),
                row("Y", "partial", number=24, evidence=""))
        rows = tuple(replace(r, revision="V2", page="12") for r in rows)
        line = self.compare(*rows, plan="Y", revision="V2", page="12")
        self.assertEqual((line.primary, line.plan_side.state), ("conflict", "affected"))
        self.assertEqual(line.plan_side.groups[0].no, (1, 3))
        self.assertEqual([(f.code, f.positions) for f in line.findings],
                         [("conflict", (1, 2, 3)), ("affected", (4,)), ("different", ()), ("duplicate", (1, 3))])
        self.assertTrue(all(f.reason and f.advice for f in line.findings))

    def test_distinct_risks_and_no_exact_page(self):
        potential = row("Y", "partial", page="", manufacturer="乙公司")
        bad = row(evidence="")
        for rows, expected in (((potential,), (1,)), ((row(), potential), (2,)),
                               ((row(), potential, bad), (2, 3))):
            line = self.compare(*rows)
            self.assertEqual(line.primary, "affected")
            self.assertEqual(line.findings[0].positions, expected)
            self.assertNotIn("absent", [f.code for f in line.findings])
        conflict = self.compare(row(), row(kind="exclude"), bad)
        self.assertEqual([f.code for f in conflict.findings], ["conflict", "affected"])

    def test_notices_leave_supported_model_intact(self):
        line = self.compare(row("XY"), row("XZ"), row("XY", source_ref="乙"), row("X", "partial", number=-2))
        self.assertEqual(line.primary, "match")
        self.assertEqual({f.code for f in line.findings}, {"other_conflict", "alternative", "auxiliary"})

    def test_primary_order(self):
        examples = (
            self.compare(row(), ref=""),
            self.compare(row(), row(manufacturer="乙")),
            self.compare(row(), row(kind="exclude")),
            self.compare(row(evidence="")),
            self.compare(row("Z")),
            self.compare(row("XY"), plan="Y"),
            self.compare(row(), page=""),
            self.compare(),
            self.compare(row("Y", "partial")),
            self.compare(row(), maker="乙"),
            self.compare(row()),
        )
        self.assertEqual(tuple(x.primary for x in examples),
                         ("blocked", "ambiguous", "conflict", "affected", "inapplicable", "different",
                          "incomplete", "absent", "insufficient", "maker", "match"))
        self.assertEqual(examples[4].findings[0].sides, ("ledger", "plan"))
        self.assertEqual(examples[8].findings[0].positions, (1,))
