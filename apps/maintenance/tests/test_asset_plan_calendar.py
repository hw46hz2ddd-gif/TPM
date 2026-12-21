from dataclasses import asdict, replace
from unittest.mock import patch
from uuid import uuid4

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.maintenance import activation_consistency, asset_plan_calendar
from apps.maintenance.asset_plan_activation_gaps import read_plan_activation_gaps
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_calendar import preflight_plan_calendar as read
from apps.maintenance.tests.calendar_fixtures import CalendarFixture, jan, sample
from apps.maintenance.tests.simulation_fixtures import SimulationFixture
from apps.maintenance.tests.test_activation_service import ReadOnly


class VersionTests(ReadOnly, CalendarFixture, TestCase):
    def test_explicit_versions_and_no_alias(self):
        self.calendar_p100()
        pk = self.asset.pk
        rows = list(sample().rows)
        rows[1] = replace(rows[1], work=False)
        second = replace(sample(), version="2", rows=rows)
        two = read(pk, candidate=second)
        three = read(pk, candidate=sample())
        self.assertEqual(two, read(pk, candidate=second))
        changed = read(pk, candidate=replace(second, version="3"))
        rows.clear()
        self.assertEqual(three.lines[0].hint.target.day, jan(9))
        self.assertEqual(three.current.counts, (0, 4, 2))
        for result in (two, changed):
            self.assertEqual(result.lines[0].hint.blocked.day, jan(10))
            self.assertEqual(len(result.coverage.data.rows), 5)
        self.assertEqual([i.item.notice for i in two.lines], ["按 C1 第 2 版试核，计划未指定版本"] * 2)
        self.assert_frozen(changed)


class ServiceTests(ReadOnly, SimulationFixture, TestCase):
    def test_boundaries(self):
        self.assertEqual(self.error_code(read, uuid4(), candidate=sample()), "asset_not_found")
        empty = read(self.make_asset("B").pk, candidate=sample())
        self.assertEqual(empty.current.state, "尚未建稿")
        self.assertEqual(empty.coverage.counts[2], 1)
        self.review(Judgment(self.m, "excluded", "无"), Judgment(self.o, "excluded", "无"))
        self.exempt()
        excluded = read(self.asset.pk, candidate=sample())
        self.assertEqual(excluded.current.counts, (0, 0, 0))
        self.assertEqual((excluded.lines, empty.lines), ((), ()))

    def test_read_only(self):
        self.ready()
        pk = self.asset.pk
        states = {"unsubmitted": "未模拟送审", "returned": "退回", "checked": "模拟核对完成", "pending": "待审"}
        for number, (state, label) in enumerate(states.items()):
            with self.subTest(state=state):
                if state != "unsubmitted":
                    self.seed_round(state, number=number)
                before = read_plan_activation_gaps(pk)
                self.assertEqual(before.simulation.state, label)
                counts = self.counts()
                with patch.object(asset_plan_calendar, "read_plan_activation_gaps",
                                  wraps=read_plan_activation_gaps) as calls:
                    with CaptureQueriesContext(connection) as queries:
                        result = read(pk, candidate=sample())
                    self.assertEqual(calls.call_count, 1)
                self.assertEqual(result.current, before.current)
                self.assertGreater(len(queries), 0)
                for query in queries:
                    sql = query["sql"].strip().upper()
                    self.assertTrue(sql.startswith("SELECT "), sql)
                    self.assertNotRegex(sql, r"FOR (NO KEY UPDATE|KEY SHARE|UPDATE|SHARE)\b")
                with self.assertNumQueries(0):
                    self.assert_frozen(result)
                    first = asdict(result)
                self.assertEqual(first, asdict(read(pk, candidate=sample())))
                self.assertEqual(counts, self.counts())
                self.assertEqual(before, read_plan_activation_gaps(pk))
        self.assertEqual(self.error_code(self.maintain, number=1, expected_round=3), "simulation_locked")

    def test_query_count(self):
        def cost(candidate):
            with CaptureQueriesContext(connection) as queries:
                report = read(self.asset.pk, candidate=candidate)
            return len(queries), len(report.lines)

        self.applicable(self.m, self.o)
        self.maintain()
        many, count = cost(sample())
        self.assertEqual(count, 2)
        self.assertEqual(cost(replace(sample(), rows=[])), (many, 2))
        self.review(Judgment(self.o, "excluded", "无"), expected_number=1)
        self.assertEqual(cost(sample()), (many, 1))

    def test_errors_and_refresh(self):
        pk = self.asset.pk
        for key in ("snapshot", "verified", "draft_number", "gaps"):
            with self.assertRaises(TypeError):
                read(pk, candidate=sample(), **{key: True})
        with patch.object(asset_plan_calendar, "read_plan_activation_gaps",
                          wraps=activation_consistency._checked_gaps):
            original = activation_consistency._read_once

            def churn(key):
                self.asset.name += "改"
                self.asset.save()
                return original(key)

            with patch.object(activation_consistency, "_read_once", side_effect=churn) as attempts:
                self.assertEqual(self.error_code(read, pk, candidate=sample()), "activation_gaps_changed")
                self.assertEqual(attempts.call_count, 2)
