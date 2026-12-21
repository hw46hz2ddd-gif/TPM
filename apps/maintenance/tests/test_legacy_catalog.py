from dataclasses import replace
from uuid import uuid4

from django.test import TestCase

from apps.maintenance.legacy_catalog import load_catalog, match_task
from apps.maintenance.legacy_rows import prepare_rows
from apps.maintenance.models import CatalogItem, CatalogReview
from apps.maintenance.tests.test_legacy_rows import ROW
from apps.maintenance.tests.test_template_versions import TemplateFixture


class LegacyCatalogTests(TemplateFixture, TestCase):
    def match(self, index, **changes):
        row, = prepare_rows(index.catalog_id, (replace(ROW, **changes),))
        return match_task(row, index)

    def unavailable(self, key, reason="catalog_unapproved"):
        index = load_catalog(key)
        self.assertEqual((index.approved, index.problem.code), (None, reason))
        match = self.match(index)
        self.assertEqual((match.target, match.candidates, match.allow_draft), (None, (), False))

    def test_unavailable(self):
        self.unavailable(uuid4(), "catalog_not_found")
        key = self.catalog_a.pk
        self.unavailable(key)
        review = self.start(self.catalog_a)
        self.unavailable(key)
        self.decide(review, passed=False)
        self.unavailable(key)
        second = self.start(self.catalog_a, 1)
        self.decide(second)
        CatalogReview._writer.filter(pk=second.pk).update(status="approved")
        self.unavailable(key)

    def test_disputed_id(self):
        self.approve(self.catalog(("001", "其他定义")))
        self.start(self.catalog_a)
        self.unavailable(self.catalog_a.pk)

    def test_damage(self):
        self.approve(self.catalog_a)
        CatalogItem._writer.filter(version=self.catalog_a, task_id="O-1").update(task_key="bad")
        self.unavailable(self.catalog_a.pk, "catalog_inconsistent")

    def test_single_candidate(self):
        self.approve_second_round()
        index = load_catalog(self.catalog_a.pk)
        self.assertEqual(index.approved.round_no, 2)
        for key, reason in ((None, "task_missing"), (12, "task_invalid"), ("1", "task_unknown")):
            match = self.match(index, task_id=key, description_cn=" 读数 ")
            self.assertEqual((match.target, match.candidates[0].item.task_id), (None, "001"))
            self.assertEqual((match.allow_draft, match.allow_period, match.issues[0].code), (False, False, reason))
        for text in ("读数。", None):
            self.assertFalse(self.match(index, task_id=None, description_cn=text).candidates)

    def test_two_candidates(self):
        version = self.catalog(("001", "读数"), ("002", "读数"))
        self.approve(version)
        match = self.match(load_catalog(version.pk), task_id=None, description_cn="读数")
        self.assertEqual([x.item.task_id for x in match.candidates], ["001", "002"])

    def test_same_name_elsewhere(self):
        self.approve(self.catalog_a)
        index = load_catalog(self.catalog_a.pk)
        match = self.match(index, description_cn="读数", cadence="daily")
        self.assertEqual((match.target.item.task_id, match.candidates, match.allow_draft), ("Straße", (), False))
        self.assertEqual([i.code for i in match.issues], ["description_changed", "cadence_changed"])
        for role in ("Operator", None, "engineer"):
            match = self.match(index, responsible=role)
            self.assertFalse(match.allow_draft or match.allow_period)

    def test_changed_group(self):
        self.approve(self.catalog_a)
        index = load_catalog(self.catalog_a.pk)
        match = self.match(index, cadence="Other")
        self.assertEqual((match.allow_draft, match.allow_period, match.issues[0].code),
                         (True, True, "cadence_changed"))
        self.assertTrue(self.match(index, description_cn=None).allow_period)

    def test_no_group(self):
        self.approve(self.catalog_a)
        match = self.match(load_catalog(self.catalog_a.pk), cadence=None)
        self.assertEqual((match.allow_draft, match.allow_period), (True, False))
