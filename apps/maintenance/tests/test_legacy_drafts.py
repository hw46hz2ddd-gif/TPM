from dataclasses import replace
from uuid import uuid4

from django.test import TestCase

from apps.maintenance.asset_maintenance_exemption import save_exemption
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_readiness import read_plan_readiness
from apps.maintenance.asset_plan_triggers import TriggerChange, save_triggers
from apps.maintenance.legacy_catalog import load_catalog, match_task
from apps.maintenance.legacy_drafts import compare_draft, index_draft
from apps.maintenance.legacy_rows import prepare_rows
from apps.maintenance.legacy_rules import Difference, assess_legacy
from apps.maintenance.models import ApplicabilityItem, ExemptionCounter, InspectionCounter
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.inspection_fixtures import InspectionFixture
from apps.maintenance.tests.test_legacy_rows import ROW
from apps.maintenance.tests.test_trigger_rules import TIME


OPERATOR = replace(ROW, task_id="001", responsible="Operator", cadence="daily", description_cn="读数")
OTHER = replace(ROW, task_id="M02", description_cn="检查", cadence="other",
                parameters={"rule": "calendar", "frequency": "quarterly"})


class LegacyFixture(InspectionFixture):
    def configure(self, pk, values=TIME):
        save_triggers(self.asset.pk, draft_number=self.version.number, expected_review_number=1, expected_number=0,
                      actor=self.actor, changes=(TriggerChange(pk, "save", values),), change_reason="对照")

    def exempt(self):
        save_exemption(self.asset.pk, draft_number=1, expected_review_number=1, expected_number=0,
                       action="record", actor=self.actor, change_reason="复核", reason="仅点检", reference="依据")


class LegacyDraftTests(LegacyFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.index = load_catalog(self.catalog_a.pk)

    def current(self):
        return read_plan_readiness(self.asset.pk)

    def line(self, raw=ROW, report=None):
        row, = prepare_rows(self.catalog_a.pk, (raw,))
        draft = index_draft(self.index.approved, report or self.current())
        return compare_draft(draft, match_task(row, self.index), assess_legacy(row))

    def test_draft_states(self):
        states = [self.line(report=read_plan_readiness(self.make_asset("B").pk)).state,
                  self.line(OTHER).state, self.line().state]
        self.review(Judgment(self.m, "excluded", "不需要"), Judgment(self.o, "applicable", "日检"))
        states += [self.line().state, self.line(OPERATOR).state]
        self.assertEqual(states, ["尚未建稿", "本稿未勾选", "待判断", "已排除", "适用"])
        self.assertEqual((self.line(OPERATOR).config_state, self.line().origin_number), ("empty", 1))

    def test_lineage(self):
        report = self.current()
        states = [self.line(report=replace(report, catalog_id=uuid4())).state,
                  self.line(report=replace(report, round_no=77)).state]
        copy_template_draft(self.key, number=1, actor=self.actor, reason="更新")
        self.submit(2)
        self.resolve(2)
        states.append(self.line().state)
        self.assertEqual(states, ["目录版本待核", "本稿无法核实", "本稿须重选"])

    def test_wrong_source_is_not_an_omission(self):
        report = self.current()
        row, other = report.rows
        origin = row.item.source
        for source in (replace(origin.source, id=987654),
                       replace(origin.source, item=replace(origin.source.item, task_id="X")),
                       replace(origin.source, version=replace(origin.source.version, id=uuid4()))):
            item = replace(row.item, source=replace(origin, source=source))
            result = self.line(report=replace(report, rows=(replace(row, item=item), other)))
            self.assertEqual((result.state, result.plan_item_id), ("本稿无法核实", None))

    def test_exempt(self):
        self.review(Judgment(self.m, "excluded", "排除"), Judgment(self.o, "applicable", "点检"))
        self.exempt()
        self.assertIn("exemption_conflict", [i.code for i in self.line().issues])
        self.assertNotIn("exemption_conflict", [i.code for i in self.line(OPERATOR).issues])
        self.assertIsNone(self.line(replace(ROW, description_cn="读数")))
        ExemptionCounter._writer.update(number=5)
        self.assertNotIn("exemption_conflict", [i.code for i in self.line().issues])
        self.assertEqual(self.line(OPERATOR).state, "适用")

    def test_quarter_to_month(self):
        self.expanded()
        self.applicable(self.other)
        self.configure(self.other, dict(TIME, rule="calendar", frequency="monthly"))
        line = self.line(OTHER)
        self.assertEqual(line.differences, (Difference("frequency", "quarterly", "monthly"),))
        self.assertEqual((line.last_number, line.origin_number, line.position), (1, 1, 4))
        self.assertEqual(line.external, ("calendar",))

    def test_reconfirm(self):
        self.applicable(self.m)
        self.configure(self.m)
        self.applicable(self.m, expected=1)
        line = self.line(replace(ROW, parameters={"basis": "变更"}))
        self.assertEqual((line.config_state, line.differences), ("reconfirm_required", ()))
        self.assertEqual((line.origin_number, line.last_number, dict(line.values)["basis"]), (2, 1, "手册"))

    def test_damage(self):
        self.applicable(self.m, self.o)
        self.configure(self.m)
        self.inspect_save(TriggerChange(self.o, "save", TIME))
        InspectionCounter._writer.update(number=2)
        bad, healthy = self.line(OPERATOR), self.line()
        self.assertEqual((bad.values, bad.differences, healthy.config_state), ((), (), "filled"))
        self.assertEqual((bad.config_state, bad.external), ("unverified", ()))
        ApplicabilityItem._writer.filter(plan_item_id=self.o).update(note="")
        self.assertEqual((self.line().state, self.line().values), ("本稿无法核实", ()))

    def test_new_draft_never_uses_old_values(self):
        self.applicable(self.m)
        self.configure(self.m)
        self.save(self.both, expected_number=1)
        self.assertEqual((self.line().state, self.line().values), ("待判断", ()))
