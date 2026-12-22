from dataclasses import replace
from importlib.util import find_spec

from django.test import TestCase

from apps.maintenance.activation_items import item_gaps
from apps.maintenance.asset_plan_activation_gaps import read_plan_activation_gaps
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_triggers import TriggerChange
from apps.maintenance.inspection_rules import assess_inspection
from apps.maintenance.models import ApplicabilityItem, ExemptionCounter, InspectionCounter, PlanItem
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.roster_fixtures import MixedRosterFixture
from apps.maintenance.trigger_rules import assess


class DocumentTests(MixedRosterFixture, TestCase):
    def current(self, pk=None):
        return read_plan_activation_gaps(pk or self.asset.pk).current

    def select(self, current):
        self.assertIsNotNone(find_spec("apps.maintenance.document_items"))
        from apps.maintenance.document_items import select_documents

        with self.assertNumQueries(0):
            return select_documents(current)

    def test_one_dependency_per_current_item(self):
        self.mixed()
        current = self.current()
        maker, = self.select(current).items
        self.assertEqual(current.counts, (0, 11, 4))
        self.assertEqual((maker.gap.position, maker.gap.task_id, maker.key, maker.model),
                         (5, "M03", ("D", "V", "1"), "X"))
        self.assertEqual([g.code for g in maker.dependencies], ["document", "calendar", "schedule", "overnight"])
        self.inspect_save(TriggerChange(self.other_o, "save", dict(maker.gap.values)), number=1)
        shared = self.select(self.current())
        self.assertEqual(([i.gap.position for i in shared.items], shared.total), ([4, 5], 2))

    def test_underlying_and_external_checks(self):
        self.mixed()
        current = self.current()

        def select(row, values, *, action=None):
            assessor = assess if row.item.source.source.item.responsible == "maintenance" else assess_inspection
            rule = assessor("other", values)
            changed = replace(row, values=rule.values, missing=rule.missing, external=rule.external)
            return self.select(replace(current, gaps=item_gaps(changed, action)))

        for row in current.rows[3:5]:
            for branch, codes in (("calendar", ["calendar"]), ("shift", ["calendar", "schedule", "overnight"]),
                                  ("condition", ["signal"]), ("", [])):
                values = dict(rule="manufacturer", document="D", revision="V", page="1")
                if branch:
                    values["underlying"] = branch
                result = select(row, values)
                item, = result.items
                self.assertEqual([g.code for g in item.dependencies if g.kind == "external"], ["document", *codes])
                self.assertEqual((result.total, result.pending), (1, not branch))
                self.assertEqual((item.key, item.model), (("D", "V", "1"), None))
                self.assertIn("model", item.missing)
            for field in ("document", "revision", "page"):
                incomplete = dict(values, model="X")
                del incomplete[field]
                item, = select(row, incomplete).items
                self.assertIsNone(item.key)
                self.assertIn(field, item.missing)
            reconfirm, = select(replace(row, state="reconfirm_required"), values).items
            self.assertTrue(reconfirm.reconfirm)
            self.assertEqual(reconfirm.key, ("D", "V", "1"))
            cleared = select(row, {}, action="clear")
            self.assertEqual((cleared.items, cleared.total, cleared.pending), ((), None, True))
            self.assertEqual(select(row, {"rule": "condition"}).total, 0)

        self.review(Judgment(self.maker, "excluded", "不适用"), expected_number=1, draft_number=2)
        self.assertEqual(self.select(self.current()).total, 0)

    def test_scope_never_revives_an_old_draft(self):
        empty = self.select(self.current(self.make_asset("B").pk))
        self.assertEqual((empty.scope, empty.total), ("no_draft", None))
        pending = self.select(self.current())
        self.assertEqual((pending.pending, pending.total), (True, None))
        self.ready()
        none = self.select(self.current())
        self.assertEqual((none.scope, none.total), ("known", 0))
        self.save(self.both, expected_number=2)
        PlanItem._writer.filter(version__number=3).delete()
        damaged = self.select(self.current())
        self.assertEqual((damaged.scope, damaged.total, damaged.items), ("unknown", None, ()))

    def test_damaged_side_and_shared_review(self):
        self.mixed()
        InspectionCounter._writer.update(number=3)
        partial = self.select(self.current())
        self.assertEqual((partial.scope, partial.total), ("partial", None))
        self.assertEqual([item.gap.task_id for item in partial.items], ["M03"])
        ApplicabilityItem._writer.filter(plan_item_id=self.m).update(note="")
        damaged = self.select(self.current())
        self.assertEqual((damaged.scope, damaged.total, damaged.items), ("unknown", None, ()))

    def test_exemption_does_not_hide_known_count(self):
        self.review(Judgment(self.m, "excluded", "无"), Judgment(self.o, "excluded", "无"))
        self.exempt()
        ExemptionCounter._writer.update(number=2)
        partial = self.select(self.current())
        self.assertEqual((partial.scope, partial.total), ("partial", 0))

    def test_history_and_replacement(self):
        self.mixed()
        original = self.select(self.current())
        round_ = self.seed_round(state="returned")
        type(round_)._writer.filter(pk=round_.pk).update(digest="broken")
        self.assertEqual(self.select(self.current()), original)
        copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
        self.submit(2)
        self.assertEqual(self.select(self.current()), original)
        self.resolve(2)
        current = self.current()
        self.assertTrue(current.reference)
        stale = self.select(current)
        self.assertEqual((stale.scope, stale.items, stale.total), ("reselect", (), None))
