from django.test import TestCase

from ..asset_plan_activation_gaps import read_plan_activation_gaps
from ..asset_plan_applicability import Judgment
from ..asset_plan_triggers import TriggerChange as C
from ..joint_scope import select_requirements
from ..models import ApplicabilityItem, ExemptionCounter, TriggerCounter
from .joint_plan_fixtures import CALENDAR, DOCUMENT, RUNTIME, SHIFT, SIGNAL, JointPlanFixture

D, B, W, S = "calendar", "roster", "documents", "signals"


def external_counts(scope):
    return [sum(g.kind == "external" for g in req.gaps) for req in scope.rows]


class JointScopeTests(JointPlanFixture, TestCase):
    def scope(self):
        current = read_plan_activation_gaps(self.asset.pk).current
        with self.assertNumQueries(0):
            return select_requirements(current)

    def test_device_a_formal_counts(self):
        self.device_a()
        current = read_plan_activation_gaps(self.asset.pk).current
        self.assertEqual((current.header.draft_number, current.counts), (2, (0, 12, 5)))
        scope = select_requirements(current)
        self.assertEqual([r.kinds for r in scope.rows], [(D,), (S,), (D, B, W), (), (D, B)])
        self.assertEqual((scope.known, scope.total, scope.device), (7, 7, ()))
        self.assertEqual(tuple(g for r in scope.rows for g in r.gaps), current.gaps)

    def test_verified_no_draft(self):
        current = read_plan_activation_gaps(self.make_asset("B").pk).current
        self.assertEqual(current.counts, (1, None, None))
        scope = select_requirements(current)
        self.assertEqual((scope.status, scope.known, scope.total, scope.rows), ("no_draft", None, None, ()))
        self.assertEqual([g.code for g in scope.device], ["create_draft"])

    def test_calendar_roles(self):
        maintenance, inspection = self.joint_draft("M01", "O01")
        self.applicable(maintenance, inspection)
        self.maintain(C(maintenance, "save", CALENDAR))
        self.inspect_save(C(inspection, "save", dict(CALENDAR, rule="calendar", frequency="weekly")))
        scope = self.scope()
        self.assertEqual([r.kinds for r in scope.rows], [(D,), (D,)])
        self.assertEqual(external_counts(scope), [1, 1])
        self.assertEqual([r.state for r in scope.rows], ["required", "required"])
        self.assertEqual((scope.status, scope.known, scope.total), ("known", 2, 2))

    def test_shift_roles(self):
        maintenance, inspection = self.joint_draft("M02", "O01")
        self.applicable(maintenance, inspection)
        self.maintain(C(maintenance, "save", SHIFT))
        self.inspect_save(C(inspection, "save", SHIFT))
        scope = self.scope()
        self.assertEqual([r.kinds for r in scope.rows], [(D, B), (D, B)])
        self.assertEqual(external_counts(scope), [3, 3])
        self.assertEqual(scope.total, 4)

    def test_shared_signal_roles(self):
        maintenance, inspection = self.joint_draft("M02", "O01")
        self.applicable(maintenance, inspection)
        self.maintain(C(maintenance, "save", SIGNAL))
        self.inspect_save(C(inspection, "save", dict(SIGNAL, condition="高温预警", reset="自动复位")))
        scope = self.scope()
        self.assertEqual([r.kinds for r in scope.rows], [(S,), (S,)])
        self.assertEqual([r.row.item.plan_item_id for r in scope.rows], [maintenance, inspection])
        self.assertEqual([dict(r.gaps[0].values)["condition"] for r in scope.rows], ["高温报警", "高温预警"])

    def test_manufacturer_variants(self):
        calendar, shift, condition = self.joint_draft("M02", "M03", "M04")
        self.applicable(calendar, shift, condition)
        self.maintain(
            C(calendar, "save", dict(CALENDAR, **DOCUMENT, underlying="calendar", frequency="weekly")),
            C(shift, "save", dict(SHIFT, **DOCUMENT, underlying="shift")),
            C(condition, "save", dict(SIGNAL, **DOCUMENT, underlying="condition")),
        )
        scope = self.scope()
        self.assertEqual([r.kinds for r in scope.rows], [(D, W), (D, B, W), (W, S)])
        self.assertEqual(external_counts(scope), [2, 4, 2])

    def test_runtime_and_dual(self):
        runtime, dual = self.joint_draft("M04", "M02")
        self.applicable(runtime, dual)
        self.maintain(C(runtime, "save", RUNTIME),
                      C(dual, "save", dict(RUNTIME, **CALENDAR, rule="dual", frequency="weekly")))
        scope = self.scope()
        self.assertEqual([r.kinds for r in scope.rows], [(), (D,)])
        self.assertEqual(external_counts(scope), [3, 4])
        self.assertEqual([r.state for r in scope.rows], ["none", "required"])
        self.assertEqual(scope.total, 1)

    def test_runtime_and_dual_rejected_for_inspection(self):
        inspection, = self.joint_draft("O01")
        self.applicable(inspection)
        for values in (RUNTIME, dict(RUNTIME, **CALENDAR, rule="dual", frequency="weekly")):
            with self.subTest(rule=values["rule"]):
                self.assertEqual(self.error_code(self.inspect_save, C(inspection, "save", values)), "invalid_trigger")

    def test_exclusion_and_exemption(self):
        maintenance, inspection = self.joint_draft("M01", "O01")
        self.review(Judgment(maintenance, "excluded", "没有该部件"), Judgment(inspection, "applicable", "班前"),
                    draft_number=2)
        self.inspect_save(C(inspection, "save", SHIFT))
        missing = self.scope()
        self.exempt()
        recorded = self.scope()
        self.assertEqual((len(recorded.device), len(missing.device)), (0, 1))
        self.assertEqual(missing.device[0].code, "record")
        self.assertEqual(missing.rows, recorded.rows)
        self.assertEqual([(r.state, r.kinds) for r in recorded.rows], [("excluded", ()), ("required", (D, B))])
        self.assertEqual((missing.total, recorded.total), (2, 2))

    def test_excluded_only(self):
        self.review(Judgment(self.m, "excluded", "无"), Judgment(self.o, "excluded", "无"))
        self.exempt()
        scope = self.scope()
        self.assertEqual((scope.status, scope.known, scope.total), ("known", 0, 0))
        self.assertEqual([r.state for r in scope.rows], ["excluded", "excluded"])

    def test_inspection_only(self):
        inspection, = self.joint_draft("O01")
        self.applicable(inspection)
        self.inspect_save(C(inspection, "save", SHIFT))
        scope = self.scope()
        self.assertEqual([r.kinds for r in scope.rows], [(D, B)])
        self.assertEqual((scope.total, len(scope.device)), (2, 1))

    def test_unknown_branch(self):
        calendar, other = self.joint_draft("M01", "M02")
        self.applicable(calendar)
        self.maintain(C(calendar, "save", CALENDAR))
        for reason in ("judgment", "rule"):
            with self.subTest(reason=reason):
                if reason == "rule":
                    self.applicable(other, expected=1)
                scope = self.scope()
                unknown = scope.rows[1]
                self.assertEqual((scope.status, scope.known, scope.total), ("pending", 1, None))
                self.assertEqual((unknown.state, unknown.pending, unknown.kinds), ("pending", True, ()))
                gap, = unknown.gaps
                self.assertEqual(gap.field or gap.code, reason)

    def test_pending_manufacturer_base(self):
        maker, = self.joint_draft("M03")
        self.applicable(maker)
        self.maintain(C(maker, "save", DOCUMENT))
        scope = self.scope()
        req, = scope.rows
        self.assertEqual((req.kinds, req.pending, scope.known, scope.total), ((W,), True, 1, None))
        self.assertEqual((req.state, scope.status), ("required", "pending"))
        self.assertEqual([g.code for g in req.gaps], ["missing", "document"])

    def test_unverified_configuration(self):
        self.device_a()
        TriggerCounter._writer.filter(version=self.version).update(number=3)
        scope = self.scope()
        self.assertEqual((scope.status, scope.known, scope.total), ("partial", 2, None))
        self.assertEqual([r.state for r in scope.rows], ["unverified"] * 4 + ["required"])
        self.assertEqual([r.kinds for r in scope.rows], [(), (), (), (), (D, B)])

    def test_damage_only_to_exemption(self):
        self.review(Judgment(self.m, "excluded", "无"), Judgment(self.o, "excluded", "无"))
        self.exempt()
        ExemptionCounter._writer.filter(version=self.version).update(number=2)
        current = read_plan_activation_gaps(self.asset.pk).current
        self.assertEqual(current.counts, (None, 0, 0))
        scope = select_requirements(current)
        self.assertEqual((scope.status, scope.known, scope.total), ("partial", 0, 0))
        self.assertEqual([r.state for r in scope.rows], ["excluded", "excluded"])

    def test_unverifiable_shared_review(self):
        self.device_a()
        ApplicabilityItem._writer.filter(plan_item_id=self.m01).update(note="")
        scope = self.scope()
        self.assertEqual((scope.status, scope.known, scope.total, scope.rows), ("damaged", None, None, ()))

    def test_reselection_stops_matching_even_when_damaged(self):
        self.device_a()
        self.replace_template()
        for damaged, status, external in ((False, "reselect", 12), (True, "damaged", 3)):
            with self.subTest(damaged=damaged):
                if damaged:
                    TriggerCounter._writer.filter(version=self.version).update(number=3)
                current = read_plan_activation_gaps(self.asset.pk).current
                scope = select_requirements(current)
                self.assertEqual((scope.status, scope.known, scope.total), (status, None, None))
                self.assertEqual((scope.rows, scope.device), ((), ()))
                self.assertEqual(scope.reference, current.reference)
                self.assertEqual(len(scope.reference), external)

    def test_known_branch_preserves_incomplete_and_stale_evidence(self):
        condition, = self.joint_draft("M02")
        self.applicable(condition)
        self.maintain(C(condition, "save", dict(rule="condition", signal="轴承温度")))
        self.applicable(condition, expected=1)
        scope = self.scope()
        req, = scope.rows
        self.assertEqual((req.kinds, req.pending, scope.total), ((S,), False, 1))
        self.assertEqual([g.code for g in req.gaps], ["reconfirm", "missing", "missing", "missing", "signal"])
