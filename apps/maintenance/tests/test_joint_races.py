"""One committed change across a whole joint candidate report (C01–C16)."""

from dataclasses import replace
from unittest import skipUnless

from django.db import connection
from django.test import TransactionTestCase

from apps.assets.models import Asset

from .. import activation_consistency as service
from ..asset_maintenance_exemption import read_exemption
from ..asset_plan_activation_gaps import read_plan_activation_gaps
from ..asset_plan_applicability import Judgment
from ..asset_plan_simulation import (
    decide_plan_review, plan_review_history, prepare_plan_review, read_plan_review, submit_plan_review,
)
from ..asset_plan_triggers import TriggerChange
from ..models import AssetPlanVersion
from ..simulation_snapshot import capture_candidate
from ..template_reviews import copy_template_draft
from .calendar_fixtures import jan
from .joint_fixtures import candidates
from .joint_plan_fixtures import CALENDAR, DOCUMENT, SHIFT, SIGNAL
from .joint_race_fixtures import JointRaceFixture
from .signal_race_fixtures import backend_pid


D, B, W, S = "calendar", "roster", "documents", "signals"
WARNING = dict(SIGNAL, condition="高温预警", reset="自动复位")
WEEKLY = dict(CALENDAR, rule="calendar", frequency="weekly")


def identity(asset):
    return asset.id, asset.asset_code, asset.name


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrent joint reads")
class JointRaceCase(JointRaceFixture, TransactionTestCase):
    mode = "standalone"
    kinds = (D, B, W, S)

    def change(self, write):
        available = candidates()
        inputs = {kind: available[kind] for kind in self.kinds}
        reader = backend_pid()
        standalone = self.mode == "standalone"
        old = None if standalone else service._point(self.asset.pk)
        trace = self.observe(inputs=inputs, writes=(write,), schedule="once")
        self.assertIsNone(trace.error)
        self.assertEqual(len(trace.commits), 1)
        self.assertNotEqual(trace.commits[0], reader)
        self.assertEqual(len(trace.attempts), 1 if standalone else 2)
        self.assertTrue(any("assets_asset" in sql for sql in trace.queries))
        before, during, fresh = trace.before, trace.during, trace.fresh
        self.assertNotEqual(before, fresh)
        self.assertEqual(during, before if standalone else fresh)
        self.assertEqual(fresh.gaps, read_plan_activation_gaps(self.asset.pk))
        new = None if standalone else service._point(self.asset.pk)
        if standalone:
            self.assertEqual(trace.points, ())
        elif W in inputs:
            self.assertEqual(trace.points, (old, new, new, new))
        else:
            # An invalid first attempt can stop before the trailing point.
            self.assertIn(trace.points, ((old, new, new), (old, new, new, new)))

        if W in inputs:
            first, last = before.sections.documents.ledger, fresh.sections.documents.ledger
            self.assertEqual(trace.ledgers, (first,) if standalone else (first,) + (last,) * 5)
        else:
            self.assertEqual(trace.ledgers, ())

        for facts, baseline in trace.attempts:
            self.assertEqual(service.build_report(facts, baseline), during.gaps)
            header = during.gaps.current.header
            self.assertEqual((facts.plan_id, facts.version_id, facts.report.asset),
                             (header.plan_id, header.version_id, header.asset))
        for report in (before, during, fresh):
            sections = report.sections
            self.assertEqual(report.summary.quality.provided, self.kinds)
            self.assertEqual(report.gaps.current.header.asset.id, self.asset.pk)
            for section in (sections.calendar, sections.roster):
                if section:
                    self.assertIs(section.current, report.gaps.current)
            for section in (sections.documents, sections.signals):
                if section:
                    self.assertIs(section.gaps, report.gaps)
            if sections.documents:
                self.assertEqual(identity(sections.documents.ledger), identity(report.gaps.current.header.asset))
        return before, fresh

    def approve_replacement(self):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
        self.submit(2)
        return self.change(lambda: self.resolve(2))


class HistoryChanges:
    def check_history(self, report, state):
        pk = self.asset.pk
        sim = report.gaps.simulation
        history = plan_review_history(pk)
        latest = history.entries[-1]
        detail = read_plan_review(pk, number=sim.number)
        self.assertEqual((history.problems, detail.problems), ((), ()))
        self.assertEqual((detail.summary, detail.snapshot), (latest, sim.snapshot))
        self.assertEqual((sim.source, latest.state), ("已核实", state))
        self.assertEqual((sim.number, sim.draft_number, sim.submitted_at, sim.decided_at, sim.note),
                         (latest.key.number, latest.draft_number, latest.submitted_at, latest.decided_at, latest.note))
        return prepare_plan_review(pk)

    def test_submission_only(self):
        self.device_a()
        pk = self.asset.pk
        preparation = prepare_plan_review(pk)
        frozen = capture_candidate(pk).snapshot
        self.assertIsNotNone(frozen)
        before, fresh = self.change(lambda: submit_plan_review(pk, actor=self.actor, expected=preparation.expected))
        self.assertEqual(before.gaps.simulation.state, "未模拟送审")
        sim = fresh.gaps.simulation
        self.assertEqual((sim.number, sim.state, sim.snapshot), (preparation.edit_round + 1, "待审", frozen))
        self.assertEqual((fresh.items, fresh.gaps.current), (before.items, before.gaps.current))
        self.assertIn("待审锁定", sim.notice)
        after = self.check_history(fresh, "pending")
        self.assertTrue(after.locked)
        self.assertIsNone(after.edit_round)
        self.assertIsNone(after.expected)

    def decision(self, action, note, title):
        self.device_a()
        pk = self.asset.pk
        submitted = submit_plan_review(pk, actor=self.actor, expected=prepare_plan_review(pk).expected)
        self.assertTrue(prepare_plan_review(pk).locked)
        before, fresh = self.change(lambda: decide_plan_review(
            pk, key=submitted.key, actor=self.peer, action=action, note=note))
        prior, sim = before.gaps.simulation, fresh.gaps.simulation
        self.assertEqual(prior.state, "待审")
        self.assertEqual((sim.number, sim.state, sim.note, sim.snapshot), (prior.number, title, note, prior.snapshot))
        self.assertIsNotNone(sim.decided_at)
        self.assertIn("已解锁", sim.notice)
        self.assertIn("不可原样重送", sim.notice)
        self.assertEqual(fresh.items, before.items)
        after = self.check_history(fresh, action)
        self.assertEqual((after.latest_key, after.locked, after.edit_round), (submitted.key, False, sim.number))
        self.assertIn("simulation_unchanged", after.blockers)

    def test_decide_or_return(self):
        self.decision("checked", "", "模拟核对完成")

    def test_decide_or_return_with_reason(self):
        self.decision("returned", "补充手册出处", "退回")

    def test_only_historical_template_changes(self):
        self.device_a()
        pk = self.asset.pk
        receipt = submit_plan_review(pk, actor=self.actor, expected=prepare_plan_review(pk).expected)
        decide_plan_review(pk, key=receipt.key, action="checked", actor=self.peer)
        previous = prepare_plan_review(pk)
        self.save(self.choice, expected_number=previous.report.draft_number, expected_round=previous.edit_round)
        self.version = AssetPlanVersion.objects.get(plan__asset_id=pk, number=previous.report.draft_number + 1)
        item = self.version.items.get().pk
        self.review(Judgment(item, "applicable", "现场"), draft_number=self.version.number,
                    expected_round=previous.edit_round)
        self.maintain(TriggerChange(item, "save", CALENDAR), expected_round=previous.edit_round)
        before, fresh = self.approve_replacement()
        old, new = before.gaps.simulation, fresh.gaps.simulation
        self.assertEqual((old.templates, new.templates), (((self.key, 1, 1),), ((self.key, 1, 2),)))
        self.assertIsNotNone(old.snapshot)
        self.assertEqual((old.snapshot, old.source), (new.snapshot, "已核实"))
        self.assertEqual(new.source, "已核实")
        changes = [d for d in fresh.gaps.comparison.provenance if d.path == "current_number"]
        self.assertEqual([(d.old.value, d.new.value) for d in changes], [((self.key, 1), (self.key, 2))])
        self.assertFalse(fresh.gaps.current.replacements)
        self.assertNotEqual(fresh.rank, 2)
        self.assertEqual((fresh.gaps.current, fresh.items), (before.gaps.current, before.items))
        self.assertEqual([i.item_id for i in fresh.items], [item])


class PlanChanges(HistoryChanges):
    def update_asset(self, **values):
        def write():
            if "asset_code" not in values:
                # Keep updated_at fixed so a timestamp-only comparison cannot pass.
                self.assertEqual(Asset.objects.filter(pk=self.asset.pk).update(**values), 1)
                return
            for name, value in values.items():
                setattr(self.asset, name, value)
            self.asset.save(update_fields=tuple(values))

        before, fresh = self.change(write)
        if W in self.kinds and "asset_code" not in values:
            self.assertEqual(fresh.sections.documents.ledger, replace(before.sections.documents.ledger, **values))
        return before, fresh

    def check_code(self, before, fresh):
        self.assertEqual(before.gaps.current.header.asset.asset_code, "A")
        self.assertEqual(fresh.gaps.current.header.asset.asset_code, "A-01")
        old, = before.sections.signals.items
        new, = fresh.sections.signals.items
        self.assertEqual((old.item.key[0], old.rank), ("a", 13))
        self.assertEqual((new.item.key[0], new.rank, new.matches.exact), ("a-01", 10, ()))
        self.assertEqual(before.sections.signals.catalog, fresh.sections.signals.catalog)
        self.assertEqual([i.code for i in fresh.items[1].issues], ["signal_missing"])

    def test_code_moves_signal_identity(self):
        self.device_a()
        self.check_code(*self.update_asset(asset_code="A-01"))

    def test_name_changes_only(self):
        self.device_a()
        before, fresh = self.update_asset(name="新名称")
        self.assertEqual(fresh.gaps.current.header.asset, replace(before.gaps.current.header.asset, name="新名称"))
        self.assertEqual((before.rank, before.items), (fresh.rank, fresh.items))

    def new_draft(self, only_draft):
        # Publish first so the writer only changes the selection and (optionally) its evidence.
        catalog_id = self.catalog_a.items.get(task_id="M02").pk
        source = replace(self.draft.items[0], catalog_item_id=catalog_id)
        choice = self.publish(replace(self.draft, items=(source,)), catalog_id)
        prior = prepare_plan_review(self.asset.pk)
        next_number = prior.report.draft_number + 1

        def write():
            self.save(choice, expected_number=prior.report.draft_number, expected_round=prior.edit_round)
            if not only_draft:
                self.version = AssetPlanVersion.objects.get(plan__asset=self.asset, number=next_number)
                item = self.version.items.get().pk
                review = self.review(Judgment(item, "applicable", "现场"), draft_number=next_number,
                                     expected_round=prior.edit_round)
                self.maintain(TriggerChange(item, "save", SIGNAL), review=review.number, expected_round=prior.edit_round)

        before, fresh = self.change(write)
        self.assertEqual([i.item_id for i in before.items], [self.m, self.o])
        version = AssetPlanVersion.objects.get(plan__asset=self.asset, number=next_number)
        row = version.items.get()
        header = fresh.gaps.current.header
        self.assertEqual((header.draft_number, header.version_id),
                         (before.gaps.current.header.draft_number + 1, version.pk))
        self.assertEqual((header.review_number, header.config_number, header.inspection_number),
                         (0, 0, 0) if only_draft else (1, 1, 0))
        item, = fresh.items
        self.assertEqual((item.item_id, item.requirement.row.item.source.source.item.task_id), (row.pk, "M02"))
        self.assertEqual(item.requirement.kinds, () if only_draft else (S,))
        self.assertEqual(item.requirement.pending, only_draft)
        self.assertEqual((fresh.summary.demand.known, fresh.summary.demand.total), (0, None) if only_draft else (1, 1))
        self.assertEqual([g.code for g in item.requirement.gaps], ["judgment"] if only_draft else ["signal"])
        self.assertEqual([i.rank for i in fresh.sections.signals.items], [] if only_draft else [13])

    def test_change_draft_and_selection(self):
        self.new_draft(only_draft=True)

    def test_change_draft_and_selection_configured(self):
        self.new_draft(only_draft=False)

    def test_review_again(self):
        self.device_a()
        prior = prepare_plan_review(self.asset.pk)
        before, fresh = self.change(lambda: self.review(
            Judgment(self.m01, "excluded", "现场无此部件"), Judgment(self.m02, "applicable", "现场重核"),
            draft_number=prior.report.draft_number, expected_number=prior.report.review_number,
            expected_round=prior.edit_round))
        self.assertEqual(fresh.gaps.current.header.review_number, before.gaps.current.header.review_number + 1)
        excluded, reconfirm, kept = fresh.items[:3]
        self.assertEqual((excluded.requirement.state, excluded.checks), ("excluded", ()))
        self.assertEqual(kept, before.items[2])
        self.assertEqual((reconfirm.requirement.row.state, reconfirm.rank), ("reconfirm_required", 4))
        signal, = fresh.sections.signals.items
        self.assertTrue(signal.item.reconfirm)
        self.assertEqual((signal.item.gap.item_id, signal.matches, signal.fields), (self.m02, None, ()))
        self.assertEqual(fresh.summary.detail.excluded, (self.m01,))

    def change_batches(self, *, maintenance, inspection):
        self.device_a()
        prior = prepare_plan_review(self.asset.pk)
        shared = dict(review=prior.report.review_number, expected_round=prior.edit_round)

        def write():
            if maintenance:
                self.maintain(TriggerChange(self.m02, "save", WARNING), number=prior.report.config_number, **shared)
            if inspection:
                change = TriggerChange(self.o01, "save", WEEKLY, remove=("shift", "shift_basis"))
                self.inspect_save(change, number=prior.report.inspection_number, **shared)

        before, fresh = self.change(write)
        old, new = before.gaps.current.header, fresh.gaps.current.header
        self.assertEqual((new.config_number, new.inspection_number),
                         (old.config_number + maintenance, old.inspection_number + inspection))
        if maintenance:
            self.assertEqual(dict(before.items[1].requirement.row.values), SIGNAL)
            updated, = fresh.sections.signals.items
            self.assertEqual((updated.item.gap.batch, updated.rank), (new.config_number, 3))
            self.assertEqual(dict(updated.item.gap.values), WARNING)
            self.assertEqual([(f.field, f.plan, f.candidate) for f in updated.fields if f.state == "different"],
                             [("condition", "高温预警", "高温报警"), ("reset", "自动复位", "人工复位")])
        else:
            self.assertEqual(fresh.items[:-1], before.items[:-1])
        if inspection:
            original, changed = before.items[-1], fresh.items[-1]
            self.assertEqual(dict(original.requirement.row.values), SHIFT)
            self.assertEqual((original.requirement.kinds, original.rank), ((D, B), 1))
            self.assertEqual(dict(changed.requirement.row.values), WEEKLY)
            self.assertEqual((changed.requirement.row.last_number, changed.requirement.kinds, changed.rank),
                             (new.inspection_number, (D,), 5))
            self.assertEqual(changed.checks[0].native.first.day.day, jan(9))
            self.assertIsNone(changed.cross.days)
            self.assertEqual([line.item.schedule.item_id for line in fresh.sections.roster.lines], [self.m03])
        else:
            self.assertEqual(fresh.items[-1], before.items[-1])
        return before, fresh

    def test_maintenance_pair(self):
        before, fresh = self.change_batches(maintenance=True, inspection=False)
        self.assertEqual(fresh.summary.formal, before.summary.formal)
        self.assertEqual(fresh.summary.formal, (0, 12, 5))

    def test_inspection_only(self):
        _, fresh = self.change_batches(maintenance=False, inspection=True)
        self.assertEqual((fresh.summary.demand.total, fresh.summary.formal), (6, (0, 10, 5)))

    def switch_base(self, base, params, kinds, codes):
        pk, = self.joint_draft("M03")
        self.applicable(pk)
        self.maintain(TriggerChange(pk, "save", dict(SIGNAL, **DOCUMENT, underlying="condition")))
        prior = prepare_plan_review(self.asset.pk)
        updated = dict(params, **DOCUMENT, underlying=base)
        change = TriggerChange(pk, "save", updated, remove=("signal", "source", "condition", "reset"))
        before, fresh = self.change(lambda: self.maintain(
            change, number=prior.report.config_number, review=prior.report.review_number,
            expected_round=prior.edit_round))
        old, new = before.items[0], fresh.items[0]
        self.assertEqual((old.requirement.kinds, new.requirement.kinds), ((W, S), kinds))
        self.assertEqual(dict(old.requirement.row.values)["underlying"], "condition")
        self.assertEqual(dict(new.requirement.row.values), updated)
        self.assertEqual({g.code for g in new.requirement.gaps if g.kind == "external"}, codes)
        self.assertEqual(fresh.summary.formal, (0, len(codes), 1))
        self.assertEqual(fresh.sections.signals.items, ())
        self.assertEqual(new.cross.links, tuple((W, kind) for kind in kinds if kind != W))

    def test_switch_manufacturer_base(self):
        self.switch_base("calendar", dict(CALENDAR, frequency="weekly"), (D, W), {"calendar", "document"})

    def test_switch_manufacturer_base_shift(self):
        self.switch_base("shift", SHIFT, (D, B, W), {"calendar", "schedule", "overnight", "document"})

    def exemption_change(self, correct):
        maintenance, inspection = self.joint_draft("M01", "O01")
        self.review(Judgment(maintenance, "excluded", "无部件"), Judgment(inspection, "applicable", "班前"),
                    draft_number=self.version.number)
        self.inspect_save(TriggerChange(inspection, "save", SHIFT))
        if correct:
            self.exempt()
        prior = prepare_plan_review(self.asset.pk)
        action, ref = ("correct", "X2") if correct else ("record", "X1")
        before, fresh = self.change(lambda: self.exempt(
            action=action, reference=ref, expected_number=prior.report.exemption_number,
            expected_review_number=prior.report.review_number, expected_round=prior.edit_round))
        self.assertEqual([gap.code for gap in before.scope.device], [] if correct else ["record"])
        self.assertEqual(before.gaps.current.exemption.reference, "X1" if correct else "")
        current = fresh.gaps.current
        self.assertEqual(current.header.exemption_number, before.gaps.current.header.exemption_number + 1)
        self.assertEqual((current.exemption.state, current.exemption.reference), ("recorded", ref))
        self.assertEqual(read_exemption(self.asset.pk).latest.action, action)
        self.assertEqual((fresh.scope.device, fresh.summary.detail.device, current.exemption.action), ((), (), None))
        self.assertEqual(fresh.items[-1], before.items[-1])
        self.assertEqual(fresh.items[-1].requirement.kinds, (D, B))
        self.assertEqual(fresh.summary.formal, (0, 3, 1))

    def test_valid_exemption_change(self):
        self.exemption_change(correct=False)

    def test_valid_exemption_change_corrected(self):
        self.exemption_change(correct=True)

    def test_current_template_replaced(self):
        self.device_a()
        before, fresh = self.approve_replacement()
        current = fresh.gaps.current
        self.assertEqual((fresh.rank, fresh.items, current.gaps), (2, (), ()))
        replacement, = current.replacements
        self.assertEqual((replacement.template.template_id, replacement.template.current_number), (self.key, 2))
        self.assertEqual(current.reference, tuple(replace(g, next_step="原稿参考") for g in before.gaps.current.gaps))
        self.assertEqual((fresh.sections.calendar.lines, fresh.sections.roster.lines, fresh.sections.signals.items),
                         ((), (), ()))
        if W in self.kinds:
            self.assertFalse(fresh.sections.documents.lines)

    def check_model(self, before, fresh):
        first, last = before.sections.documents, fresh.sections.documents
        self.assertEqual((first.ledger.model, last.ledger.model), ("X", "Y"))
        self.assertEqual(first.catalog, last.catalog)
        page, = last.catalog.data.rows
        self.assertEqual((page.kind, page.models, page.evidence), ("complete", ("Y",), "本页仅适用于 Y"))
        old, = first.lines
        new, = last.lines
        self.assertEqual(new.location.key, ("D", "V3", "12"))
        self.assertEqual((old.relation, old.ledger_side.state, old.plan_side.state), ("same", "no", "no"))
        self.assertEqual((new.relation, new.ledger_side.model, new.ledger_side.state), ("different", "Y", "yes"))
        self.assertEqual(new.plan_side, old.plan_side)
        self.assertEqual([(f.code, f.sides) for f in old.findings], [("inapplicable", ("ledger", "plan"))])
        self.assertEqual([(f.code, f.sides) for f in new.findings],
                         [("inapplicable", ("plan",)), ("different", ("ledger", "plan"))])
        self.assertEqual([i.code for i in fresh.items[2].issues], ["inapplicable", "different", "rest_on_shift"])

    def test_code_and_model_atomically(self):
        self.device_a()
        before, fresh = self.update_asset(asset_code="A-01", model="Y")
        self.check_code(before, fresh)
        if W in self.kinds:
            self.check_model(before, fresh)
        else:
            self.assertIsNone(fresh.sections.documents)

    def test_both_batches_atomically(self):
        before, fresh = self.change_batches(maintenance=True, inspection=True)
        summary = fresh.summary
        documents = W in self.kinds
        self.assertEqual(summary.quality.ranks, (4, 6, 6 if documents else None, 6))
        self.assertEqual(summary.quality, before.summary.quality)
        demand = summary.demand
        self.assertEqual((demand.known, demand.total, demand.supplied, demand.missing),
                         (6, 6, 6, 0) if documents else (6, 6, 5, 1))
        self.assertEqual((demand.done, demand.partial, demand.blocked), (6 if documents else 5, 0, 0))
        self.assertEqual((summary.detail.rows, summary.detail.required, summary.detail.none), (5, 4, (self.m04,)))
        self.assertEqual(summary.detail.counts, (2, 0, 0, 0, 2))
        self.assertEqual(summary.index.affected_ids, (self.m02, self.m03))
        single = [(self.m02, "condition_difference"), (self.m02, "reset_difference")]
        self.assertEqual([(f.item_id, f.code) for f in summary.index.single],
                         single + ([(self.m03, "inapplicable")] if documents else []))
        self.assertEqual([(c.item_id, c.kind) for c in summary.index.missing], [] if documents else [(self.m03, W)])
        self.assertEqual([i.item_id for i in before.summary.index.cross], [self.m03, self.o01])
        self.assertEqual([(i.item_id, i.code, i.target, i.positions) for i in summary.index.cross],
                         [(self.m03, "rest_on_shift", jan(10), ((D, (2,)), (B, (4,))))])
        self.assertEqual((before.summary.formal, summary.formal), ((0, 12, 5), (0, 10, 5)))


class JointRacesTests(PlanChanges, JointRaceCase):
    def test_ledger_model_only(self):
        self.device_a()
        before, fresh = self.update_asset(model="Y")
        self.assertEqual(fresh.gaps, before.gaps)
        self.check_model(before, fresh)

    def test_ledger_manufacturer_only(self):
        self.device_a()
        before, fresh = self.update_asset(manufacturer="乙公司")
        self.assertEqual(fresh.gaps, before.gaps)
        first, last = before.sections.documents, fresh.sections.documents
        self.assertEqual((first.ledger.manufacturer, last.ledger.manufacturer), ("甲公司", "乙公司"))
        old, = first.lines
        new, = last.lines
        self.assertEqual((old.makers, new.makers), (("same",), ("different",)))
        self.assertEqual((new.relation, new.ledger_side, new.plan_side),
                         (old.relation, old.ledger_side, old.plan_side))
        self.assertEqual([f.code for f in new.findings], ["inapplicable", "maker"])
        self.assertEqual([i.code for i in fresh.items[2].issues], ["inapplicable", "maker", "rest_on_shift"])


class OuterJointRacesTests(JointRacesTests):
    mode = "outer"


class ManualJointRacesTests(JointRacesTests):
    mode = "manual"


class NoDocumentRaces(PlanChanges, JointRaceCase):
    kinds = (D, B, S)


class OuterNoDocumentRaces(NoDocumentRaces):
    mode = "outer"


class ManualNoDocumentRaces(NoDocumentRaces):
    mode = "manual"


class NoCandidateRaces(HistoryChanges, JointRaceCase):
    kinds = ()


class OuterNoCandidateRaces(NoCandidateRaces):
    mode = "outer"


class ManualNoCandidateRaces(NoCandidateRaces):
    mode = "manual"
