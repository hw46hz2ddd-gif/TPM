from dataclasses import asdict, replace
from unittest.mock import patch
from uuid import uuid4

from django.db import connection

from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.assets.models import Asset
from .. import activation_consistency as consistency, asset_plan_documents as service
from ..asset_plan_activation_gaps import read_plan_activation_gaps
from ..asset_plan_calendar import preflight_plan_calendar
from ..asset_plan_documents import preflight_plan_documents as read
from ..asset_plan_roster import preflight_plan_roster
from ..asset_plan_simulation import (
    decide_plan_review, plan_review_history, prepare_plan_review, read_plan_review, submit_plan_review,
)
from ..asset_plan_triggers import TriggerChange
from ..document_input import prepare_documents
from ..models import ApplicabilityItem
from ..simulation_snapshot import pack, unpack
from ..template_reviews import copy_template_draft
from .calendar_fixtures import sample
from .document_fixtures import doc01
from .roster_fixtures import MixedRosterFixture, r1
from .test_activation_service import ReadOnly
from .test_trigger_rules import TIME


class DocumentServiceTests(ReadOnly, MixedRosterFixture, TestCase):
    def test_public_m03_reflects_new_ledger(self):
        self.mixed()
        pk = self.asset.pk
        before = read(pk, candidate=doc01())
        saved = asdict(before)
        Asset.objects.filter(pk=pk).update(model="X")
        after = read(pk, candidate=doc01())
        self.assertEqual((before.ledger.model, after.ledger.model), ("示例", "X"))
        self.assertEqual((before.lines[0].primary, after.lines[0].primary), ("inapplicable", "match"))
        self.assertEqual(before.gaps.current.counts, (0, 11, 4))
        self.assertEqual(after.gaps.current.counts, (0, 11, 4))
        self.assertEqual(before.lines[0].location.page.groups[0].positions, (1,))
        with self.assertNumQueries(0):
            self.assert_frozen(before)
            self.assertEqual(asdict(before), saved)

    def test_no_override_or_malformed_input_before_sql(self):
        pk = self.asset.pk
        with self.assertNumQueries(0):
            with self.assertRaises(TypeError):
                read(pk, doc01())
            for key in ("draft_number", "round", "manufacturer", "selected_rows", "force", "verified"):
                with self.assertRaises(TypeError):
                    read(pk, candidate=doc01(), **{key: True})
            for bad in (None, {}, replace(doc01(), rows=set())):
                with self.assertRaises(TypeError):
                    read(pk, candidate=bad)
        for invalid in (str(pk), uuid4()):
            self.assertEqual(self.error_code(read, invalid, candidate=doc01()), "asset_not_found")

    def test_unusable_header_and_empty_list_are_distinct(self):
        self.mixed()
        bad = read(self.asset.pk, candidate=replace(doc01(), ref=""))
        empty = read(self.asset.pk, candidate=replace(doc01(), rows=[]))
        self.assertEqual((bad.quality_state, bad.stats.blocked), ("invalid_header", 1))
        self.assertEqual((empty.quality_state, empty.stats.clarify), ("empty", 1))

    def test_unknown_scope_is_not_zero(self):
        empty = read(self.make_asset("B").pk, candidate=doc01())
        self.ready()
        known = read(self.asset.pk, candidate=doc01())
        ApplicabilityItem._writer.filter(plan_item_id=self.m).update(note="")
        unknown = read(self.asset.pk, candidate=doc01())
        self.assertEqual([(r.overall, r.stats.total, r.lines) for r in (empty, known, unknown)],
                         [("no_draft", None, ()), ("none", 0, ()), ("unknown", None, ())])

    def check_state(self, state):
        pk = self.asset.pk

        def evidence():
            with patch.object(consistency, "read_ledger", wraps=consistency.read_ledger) as ledger:
                values = (read_plan_activation_gaps(pk), prepare_plan_review(pk), plan_review_history(pk),
                          preflight_plan_calendar(pk, candidate=sample()), preflight_plan_roster(pk, roster=r1()),
                          self.counts())
                self.assertEqual(ledger.call_count, 0)
                return values

        before = evidence()
        self.assertEqual(before[0].simulation.state, state)
        if state == "待审":
            self.assertEqual(self.error_code(self.maintain, number=1, expected_round=1), "simulation_locked")
        with CaptureQueriesContext(connection) as queries:
            report = read(pk, candidate=doc01())
        self.assertTrue(queries.captured_queries)
        for query in queries:
            sql = " ".join(query["sql"].upper().split())
            self.assertTrue(sql.startswith("SELECT "), sql)
            self.assertNotRegex(sql, r"FOR (NO KEY UPDATE|KEY SHARE|UPDATE|SHARE)\b")
        self.assertEqual(report.gaps, before[0])
        self.assertEqual(evidence(), before)
        if state == "待审":
            self.assertEqual(self.error_code(self.maintain, number=1, expected_round=1), "simulation_locked")
        with self.assertNumQueries(0):
            self.assert_frozen(report)
            asdict(report)
        return report

    def test_state_and_legacy_contracts(self):
        self.mixed()
        pk = self.asset.pk
        self.check_state("未模拟送审")
        receipt = submit_plan_review(pk, actor=self.actor, expected=prepare_plan_review(pk).expected)
        self.check_state("待审")
        decide_plan_review(pk, key=receipt.key, action="returned", actor=self.peer, note="请核对")
        self.check_state("退回")
        self.assertIn("simulation_unchanged", prepare_plan_review(pk).blockers)
        self.maintain(TriggerChange(self.m, "save", dict(TIME, basis="补充依据")), number=1, expected_round=1)
        self.check_state("退回")
        self.assertTrue(prepare_plan_review(pk).changed)

    def test_pending_replacement_preserves_lock_and_reference(self):
        self.mixed()
        self.seed_round()
        copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
        self.submit(2)
        self.assertEqual(len(self.check_state("待审").lines), 1)
        self.resolve(2)
        stale = self.check_state("待审")
        self.assertFalse(stale.lines)
        self.assertTrue(stale.gaps.current.reference)
        self.assertIn("退回", stale.gaps.simulation.notice)
        self.assertIn("另建稿", stale.gaps.current.replacements[0].next_step)

    def test_format_one_survives_register_change(self):
        self.mixed()
        row = self.seed_round("checked")
        payload, digest = row.payload, row.digest
        pk = self.asset.pk
        original = read_plan_review(pk, number=1).snapshot
        self.assertEqual(payload["format"], 1)
        self.assertEqual(set(payload["header"]["asset"]), {"id", "asset_code", "name"})
        Asset.objects.filter(pk=pk).update(model="X", manufacturer="甲公司")
        report = self.check_state("模拟核对完成")
        self.assertEqual((report.ledger.model, report.ledger.manufacturer), ("X", "甲公司"))
        row.refresh_from_db()
        self.assertEqual((row.payload, row.digest), (payload, digest))
        self.assertEqual(pack(unpack(payload, digest)), (payload, digest))
        self.assertEqual(report.gaps.simulation.snapshot, original)
        self.assertEqual(read_plan_review(pk, number=1).snapshot, original)
        self.assertEqual(self.error_code(unpack, payload, "broken"), "simulation_snapshot_invalid")

    def test_query_cost_and_frozen_evidence(self):
        self.mixed()
        pk = self.asset.pk
        for items in (1, 2):
            with CaptureQueriesContext(connection) as direct:
                consistency.consistent_document_source(pk)
            for size in (0, 2, 200):
                candidate = replace(doc01(), rows=doc01().rows * (size // 2))
                with (self.subTest(items=items, size=size),
                      patch.object(service, "prepare_documents", wraps=prepare_documents) as prepare,
                      patch.object(service, "analyze_pages", wraps=service.analyze_pages) as analyze,
                      patch.object(service, "consistent_document_source",
                                   wraps=consistency.consistent_document_source) as source):
                    with self.assertNumQueries(len(direct)):
                        report = read(pk, candidate=candidate)
                    self.assertEqual((prepare.call_count, analyze.call_count, source.call_count), (1, 1, 1))
                    self.assertEqual((len(report.lines), report.catalog.quality.total), (items, size))
            if items == 1:
                values = dict(report.lines[0].item.gap.values)
                self.inspect_save(TriggerChange(self.other_o, "save", values), number=1)

    def test_f5_no_second_budget_or_mutable_candidate(self):
        self.mixed()
        pk = self.asset.pk
        original_data = prepare_documents(doc01())
        real_read = consistency.read_ledger

        for persistent in (False, True):
            candidate = doc01()
            observations = []

            def drift(asset_id):
                ledger = real_read(asset_id)
                observations.append(ledger)
                if len(observations) == 3:
                    candidate.rows[0].models.append("示例")
                    candidate.rows.pop()
                if len(observations) == 2 or persistent and len(observations) == 5:
                    return replace(ledger, model="X")
                return ledger

            def checked(asset_id):
                return consistency._checked_pair(asset_id, with_ledger=True)

            with (self.subTest(persistent=persistent),
                  patch.object(consistency, "read_ledger", drift),
                  patch.object(consistency, "_read_once", wraps=consistency._read_once) as attempts,
                  patch.object(service, "consistent_document_source", side_effect=checked) as source,
                  patch.object(service, "prepare_documents", wraps=prepare_documents) as prepare,
                  patch.object(service, "build_document_report", wraps=service.build_document_report) as build):
                if persistent:
                    self.assertEqual(self.error_code(read, pk, candidate=candidate), "documents_changed")
                    self.assertEqual(build.call_count, 0)
                else:
                    retried = read(pk, candidate=candidate)
                    self.assertEqual((retried.ledger.model, retried.lines[0].primary), ("示例", "inapplicable"))
                    self.assertEqual(retried.catalog.data, original_data)
                self.assertEqual((prepare.call_count, source.call_count, attempts.call_count), (1, 1, 2))
                self.assertEqual(len(observations), 6)

    def test_recheck_after_mutating_original_lists(self):
        self.mixed()
        pk = self.asset.pk
        candidate = doc01()
        first = read(pk, candidate=candidate)
        saved = asdict(first)
        self.assertEqual(read(pk, candidate=candidate), first)
        candidate.rows[0].models.append("示例")
        candidate.rows.pop()
        again = read(pk, candidate=candidate)
        self.assertEqual(again.catalog.data, prepare_documents(candidate))
        self.assertEqual((first.catalog.quality.total, again.catalog.quality.total), (2, 1))
        self.assertEqual((first.lines[0].ledger_side.state, again.lines[0].ledger_side.state), ("no", "yes"))
        with self.assertNumQueries(0):
            self.assert_frozen(first)
            self.assertEqual(asdict(first), saved)
