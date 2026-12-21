from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
import json

from django.test import TestCase

from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_triggers import TriggerChange as C
from apps.maintenance.simulation_snapshot import capture_candidate, pack, unpack
from apps.maintenance.tests.simulation_fixtures import SimulationFixture
from apps.maintenance.tests.test_trigger_rules import FIRST, TIME


class SnapshotTests(SimulationFixture, TestCase):
    def snap(self):
        result = capture_candidate(self.asset.pk)
        self.assertIsNotNone(result.snapshot, result.problem)
        return result.snapshot

    def test_order_excluded_external(self):
        self.ready()
        snap = self.snap()
        self.assertEqual(tuple(r.position for r in snap.rows), (1, 2, 3))
        self.assertEqual((snap.rows[1].judgment.status, snap.rows[1].config), ("excluded", None))
        self.assertEqual(snap.external, ((self.m, "calendar"), (self.other_o, "calendar"),
                                         (self.other_o, "schedule"), (self.other_o, "overnight")))
        self.assertEqual(snap.rows[0].source.steps[1].action, "查看窗口")
        self.assertEqual(snap.rows[1].source.source.item.task_id, "001")
        self.assertEqual(snap.rows[0].task_key, "strasse")

    def test_row_origin_and_exact_values(self):
        self.expanded()
        self.applicable(self.m, self.month, self.other)
        self.review(Judgment(self.o, "excluded", "免检"), expected_number=1, draft_number=2, actor=self.peer)
        dual = dict(TIME, rule="dual", unit="hours", baseline=0, threshold=Decimal("12.500"),
                    sampled_at=FIRST, source="M1")
        maker = dict(rule="manufacturer", model="M", document="D", revision="2", page="8",
                     underlying="condition", signal="温度", source="T1", condition="高", reset="复位")
        self.maintain(C(self.m, "save", dual), C(self.other, "save", maker), review=2)
        self.maintain(C(self.month, "save", TIME), number=1, review=2, actor=self.actor, change_reason="月度")
        snap = unpack(*pack(self.snap()))
        cfg = snap.rows[0].config
        self.assertEqual((cfg.number, cfg.actor_id, cfg.change_reason), (1, self.peer.pk, "首批依据"))
        self.assertEqual(snap.rows[0].judgment.origin.actor_id, self.actor.pk)
        self.assertEqual(snap.rows[3].external, ("document", "signal"))
        values = dict(cfg.values)
        self.assertEqual((values["baseline"], str(values["threshold"]), values["first_due"].tzinfo.key),
                         (0, "12.500", "Asia/Shanghai"))

    def test_exemption_and_obsolete(self):
        self.review(Judgment(self.m, "excluded", "无需"), Judgment(self.o, "excluded", "无"))
        self.exempt()
        e = unpack(*pack(self.snap())).exemption
        self.assertEqual((e.reason, e.reference, e.excluded), ("仅点检", "X1", (self.m,)))
        self.applicable(self.m, expected=1)
        self.maintain(review=2)
        e = self.snap().exemption
        self.assertEqual((e.state, e.reason, e.number), ("obsolete", "", 1))

    def test_round_trip(self):
        self.ready()
        snap = self.snap()
        payload, digest = pack(snap)
        with self.assertNumQueries(0):
            restored = unpack(json.loads(json.dumps(payload)), digest)
        self.assertEqual(restored, snap)
        payload["rows"].clear()
        self.assertEqual(len(restored.rows), 3)
        self.assertEqual(self.error_code(unpack, payload, digest), "simulation_snapshot_invalid")

    def test_invalid_snapshot(self):
        self.ready()
        payload, _ = pack(self.snap())
        for mutate in (lambda p: p.update(format=2), lambda p: p["rows"].reverse(),
                       lambda p: p["rows"][0].update(position=True),
                       lambda p: p["rows"][1].update(plan_item_id=self.m),
                       lambda p: p["header"].update(item_count=1), lambda p: p.pop("external"),
                       lambda p: p["rows"][0].update(task_key="001"),
                       lambda p: p["rows"][2]["config"].update(values={"rule": "runtime"}),
                       lambda p: p["rows"][0]["source"]["source"]["version"].update(id=str(self.asset.pk))):
            p = deepcopy(payload)
            mutate(p)
            digest = sha256(json.dumps(p, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
            self.assertEqual(self.error_code(unpack, p, digest), "simulation_snapshot_invalid")

    def test_conflicting_judgment_links(self):
        self.ready()
        snap = self.snap()
        first, second, third = snap.rows
        original = second.judgment
        for change in (dict(id=first.judgment.id), dict(origin_id=snap.header.review_id + 1),
                       dict(origin=replace(original.origin, reason="不同理由")),
                       dict(origin=replace(original.origin, actor_id=0))):
            with self.subTest(change=change):
                row = replace(second, judgment=replace(original, **change))
                altered = replace(snap, rows=(first, row, third))
                self.assertEqual(self.error_code(unpack, *pack(altered)), "simulation_snapshot_invalid")

    def test_conflicting_prior_reviews_and_batch_links(self):
        self.expanded()
        self.applicable(self.m, self.month, self.other)
        self.review(Judgment(self.o, "excluded", "免检"), expected_number=1, draft_number=2)
        self.maintain(C(self.m, "save", TIME), C(self.month, "save", TIME), review=2)
        signal = dict(rule="condition", signal="温度", source="T1", condition="高", reset="复位")
        self.maintain(C(self.other, "save", signal), number=1, review=2)
        snap = self.snap()
        first, second, third, last = snap.rows
        for change in (dict(entry_id=first.config.entry_id), dict(actor_id=self.actor.pk),
                       dict(change_reason="另一个批次"), dict(batch_id=last.config.batch_id),
                       dict(batch_id=last.config.batch_id + 1)):
            with self.subTest(change=change):
                altered = replace(third, config=replace(third.config, **change))
                invalid = replace(snap, rows=(first, second, altered, last))
                self.assertEqual(self.error_code(unpack, *pack(invalid)), "simulation_snapshot_invalid")
        for pk in (snap.header.review_id, snap.header.review_id + 1):
            with self.subTest(pk=pk):
                row = replace(first, judgment=replace(first.judgment, origin_id=pk))
                invalid = replace(snap, rows=(row, second, third, last))
                self.assertEqual(self.error_code(unpack, *pack(invalid)), "simulation_snapshot_invalid")

    def test_blockers(self):
        self.assertIsNone(capture_candidate(self.asset.pk).snapshot)
        self.ready()
        self.replace_template()
        self.assertIsNone(capture_candidate(self.asset.pk).snapshot)
