from dataclasses import asdict, replace
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.maintenance import activation_consistency, asset_plan_roster
from apps.maintenance.asset_plan_activation_gaps import read_plan_activation_gaps
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_calendar import preflight_plan_calendar
from apps.maintenance.asset_plan_roster import preflight_plan_roster as read
from apps.maintenance.asset_plan_simulation import (
    decide_plan_review, plan_review_history, prepare_plan_review, submit_plan_review,
)
from apps.maintenance.asset_plan_triggers import TriggerChange
from apps.maintenance.calendar_coverage import summarize
from apps.maintenance.calendar_input import prepare
from apps.maintenance.roster_input import ShiftRow
from apps.maintenance.tests.calendar_fixtures import CalendarFixture, jan, sample
from apps.maintenance.tests.roster_fixtures import MixedRosterFixture, at, r1
from apps.maintenance.tests.simulation_fixtures import SimulationFixture
from apps.maintenance.tests.test_activation_service import ReadOnly
from apps.maintenance.tests.test_trigger_rules import TIME


class VersionTests(ReadOnly, CalendarFixture, TestCase):
    def test_only_this_version_and_no_alias(self):
        self.calendar_p100()
        pk = self.asset.pk
        rows, dates = list(r1().rows), list(sample().rows)
        second, calendar = replace(r1(), rows=rows), replace(sample(), rows=dates)
        a, b = rows
        two = read(pk, roster=second, calendar=calendar)
        three = read(pk, roster=replace(second, version="3", rows=[replace(a, end=at(10, 3)), b]), calendar=calendar)
        again = read(pk, roster=second, calendar=calendar)
        corrected = read(pk, roster=replace(second, version="3"), calendar=calendar)
        self.assertEqual((rows, dates), (list(r1().rows), list(sample().rows)))
        rows.clear()
        dates.clear()
        changed = read(pk, roster=second, calendar=calendar)
        self.assertEqual(two, again)
        self.assertNotEqual(two, three)
        results = (two, three, again, corrected)
        self.assertEqual([r.lines[0].match.facts[0].relation for r in results], ["end", "inside", "end", "end"])
        self.assertEqual([r.coverage.timed.data.header.version for r in results], ["2", "3", "2", "3"])
        self.assertEqual((len(two.coverage.timed.data.rows), two.lines[0].days.attributed.rows[0].number), (2, 9))
        self.assertEqual((changed.coverage.counts, changed.lines[0].days.natural.state), ((0, 0), "missing"))
        self.assertIn("计划未指定班表版本", two.lines[0].item.notice)
        self.assert_frozen(two)
        bare = read(pk, roster=replace(r1(), rows=[replace(a, number=True), b]))
        self.assertEqual((bare.lines[0].match.day, len(bare.lines[0].match.facts)), (jan(9), 2))
        self.assertEqual((bare.current, bare.formal, bare.scope), (two.current, two.formal, two.scope))


class ServiceTests(ReadOnly, SimulationFixture, TestCase):
    def test_errors_and_no_override(self):
        pk = self.asset.pk
        for invalid in (str(pk), uuid4()):
            self.assertEqual(self.error_code(read, invalid, roster=r1()), "asset_not_found")
        empty = read(self.make_asset("B").pk, roster=r1())
        self.assertEqual((empty.current.counts, empty.lines), ((1, None, None), ()))
        self.assertTrue(empty.coverage.gaps)
        with self.assertNumQueries(0):
            for key in ("draft_number", "snapshot", "selected_rows", "verified", "force", "gaps"):
                with self.assertRaises(TypeError):
                    read(pk, roster=r1(), **{key: True})
            for roster, calendar in ((None, None), (r1(), {}), (r1(), replace(sample(), rows=set()))):
                with self.assertRaises(TypeError):
                    read(pk, roster=roster, calendar=calendar)

    def check_state(self, expected_state):
        pk = self.asset.pk

        def evidence():
            return (read_plan_activation_gaps(pk), prepare_plan_review(pk), plan_review_history(pk),
                    preflight_plan_calendar(pk, candidate=sample()), self.counts())

        before = evidence()
        self.assertEqual(before[0].simulation.state, expected_state)
        if expected_state == "待审":
            self.assertEqual(self.error_code(self.maintain, number=1, expected_round=1), "simulation_locked")
        with (patch.object(asset_plan_roster, "read_plan_activation_gaps", wraps=read_plan_activation_gaps) as calls,
              patch.object(asset_plan_roster, "prepare", wraps=prepare) as prepares,
              patch.object(asset_plan_roster, "summarize", wraps=summarize) as summaries):
            with CaptureQueriesContext(connection) as queries:
                result = read(pk, roster=r1(), calendar=sample())
            self.assertEqual((calls.call_count, prepares.call_count, summaries.call_count), (1, 1, 1))
        self.assertEqual(result.current, before[0].current)
        self.assertGreater(len(queries), 0)
        for q in queries:
            sql = q["sql"].strip().upper()
            self.assertTrue(sql.startswith("SELECT "), sql)
            self.assertNotRegex(sql, r"FOR (NO KEY UPDATE|KEY SHARE|UPDATE|SHARE)\b")
        with self.assertNumQueries(0):
            self.assert_frozen(result)
            asdict(result)
        self.assertEqual(evidence(), before)
        if expected_state == "待审":
            self.assertEqual(self.error_code(self.maintain, number=1, expected_round=1), "simulation_locked")

    def test_read_only_in_every_state(self):
        self.ready()
        self.check_state("未模拟送审")
        pk = self.asset.pk
        receipt = submit_plan_review(pk, actor=self.actor, expected=prepare_plan_review(pk).expected)
        self.check_state("待审")
        decide_plan_review(pk, key=receipt.key, action="returned", actor=self.peer, note="请核对")
        self.check_state("退回")
        self.maintain(TriggerChange(self.m, "save", dict(TIME, basis="补充依据")), number=1, expected_round=1)

    def test_checked(self):
        self.ready()
        self.seed_round("checked")
        self.check_state("模拟核对完成")

    def test_bounded_refresh(self):
        original = activation_consistency._read_once

        def churn(pk):
            self.asset.name += "改"
            self.asset.save()
            return original(pk)

        with (patch.object(asset_plan_roster, "read_plan_activation_gaps", wraps=activation_consistency._checked_gaps),
              patch.object(activation_consistency, "_read_once", side_effect=churn) as attempts):
            code = self.error_code(read, self.asset.pk, roster=r1(), calendar=sample())
            self.assertEqual((code, attempts.call_count), ("activation_gaps_changed", 2))


class CostTests(MixedRosterFixture, TestCase):
    def test_no_queries_beyond_one_read(self):
        self.mixed()
        pk = self.asset.pk
        times = [at(9, 0) + timedelta(minutes=m) for m in range(201)]
        many = [ShiftRow("A", start, end) for start, end in zip(times, times[1:])]
        for expected in (3, 2):
            with CaptureQueriesContext(connection) as direct:
                read_plan_activation_gaps(pk)
            for rows, calendar in (([], None), (r1().rows, sample()), (many, sample())):
                with (patch.object(asset_plan_roster, "prepare", wraps=prepare) as prepares,
                      patch.object(asset_plan_roster, "summarize", wraps=summarize) as summaries):
                    with self.assertNumQueries(len(direct)):
                        result = read(pk, roster=replace(r1(), rows=rows), calendar=calendar)
                    self.assertEqual(len(result.lines), expected)
                    self.assertEqual((prepares.call_count, summaries.call_count), (int(bool(calendar)),) * 2)
            if expected == 3:
                self.review(Judgment(self.other_o, "excluded", "不适用"), draft_number=2, expected_number=1)
