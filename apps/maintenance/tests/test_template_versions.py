from dataclasses import replace
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.maintenance.models import CatalogDecision, CatalogItem
from apps.maintenance.template_drafts import ItemDraft, StepDraft, TemplateDraft, prepare_draft
from apps.maintenance.tests.test_catalog_history import HistoryFixture


class TemplateFixture(HistoryFixture):
    def setUp(self):
        super().setUp()
        self.catalog_a = self.catalog(("001", "读数"))
        self.draft = self.content(self.catalog_a)

    def content(self, catalog):
        weekly = catalog.items.get(task_id="Straße")
        daily = catalog.items.get(task_id="001")
        first = StepDraft(" 读数 ", "参照刻线", "在标示区间内", "记录读数和单位")
        last = StepDraft("查看窗口", "示例图", "没有渗漏", "记录有无渗漏")
        return TemplateDraft(
            catalog.pk, " 例行检查 ", " 示例机组 ", " 手册 ", " V1 ", " 首次编制 ",
            (ItemDraft(weekly.pk, " 复核结果 ", (first, last)), ItemDraft(daily.pk, "核对记录", (first,))),
        )

    def approve_second_round(self):
        self.decide(self.start(self.catalog_a), passed=False)
        review = self.start(self.catalog_a, 1)
        self.decide(review)
        self.decide(review, "business")
        return review


class DraftValidationTests(TemplateFixture, TestCase):
    def test_second_round_sources(self):
        second = self.approve_second_round()
        prepared = prepare_draft(self.draft)
        self.assertEqual((prepared.review_id, prepared.round_no), (second.pk, 2))
        weekly, daily = self.draft.items
        self.assertEqual(tuple(s.id for s in prepared.sources), (weekly.catalog_item_id, daily.catalog_item_id))
        self.assertEqual([s.item.task_id for s in prepared.sources], ["Straße", "001"])
        self.assertEqual(prepared.draft.name, "例行检查")
        self.assertEqual(prepared.draft.items[0].acceptance, "复核结果")
        self.assertEqual(prepared.draft.items[0].steps[0].action, "读数")
        self.assertEqual(self.draft.name, " 例行检查 ")

    def test_ineligible_rounds_and_damaged_evidence(self):
        def blocked():
            self.assert_error("catalog_unapproved", prepare_draft, self.draft)

        blocked()
        review = self.start(self.catalog_a)
        self.decide(review)
        blocked()
        self.decide(review, "business", passed=False)
        blocked()
        second = self.start(self.catalog_a, 1)
        self.decide(second)
        decision = self.decide(second, "business")
        CatalogDecision._writer.filter(pk=decision.pk).update(reference=" ")
        blocked()

    def test_broken_unselected_source_is_rejected(self):
        self.legacy(self.catalog_a)
        CatalogItem._writer.filter(version=self.catalog_a, task_id="O-1").update(task_key="oops")
        self.assert_error("catalog_inconsistent", prepare_draft, self.draft)

    def test_mixed_unknown_duplicate_and_non_integer_rows(self):
        self.approve(self.catalog_a)
        other = self.catalog(("001", "读数"), ("002", "清洁"))
        self.approve(other)
        weekly, daily = self.draft.items
        for key in (other.items.get(task_id="001").pk, weekly.catalog_item_id, 99999999,
                    True, False, float(daily.catalog_item_id), str(daily.catalog_item_id), 0, -1, None):
            with self.subTest(key=key):
                items = (weekly, replace(daily, catalog_item_id=key))
                self.assert_error("invalid_selection", prepare_draft, replace(self.draft, items=items))

    def test_text_and_shape_validation(self):
        self.approve(self.catalog_a)
        draft = self.draft
        item = draft.items[0]
        step = item.steps[1]
        for field in ("name", "scope", "source_ref", "source_version", "reason"):
            self.assert_error("invalid_draft", prepare_draft, replace(draft, **{field: "　"}))
        for bad in (None, (), [item], (None,)):
            self.assert_error("invalid_draft", prepare_draft, replace(draft, items=bad))
        for bad in (None, (), [step], (None,)):
            invalid = replace(item, steps=bad)
            self.assert_error("invalid_draft", prepare_draft, replace(draft, items=(invalid,)))
        for bad in (None, 1, " "):
            invalid = replace(item, acceptance=bad)
            self.assert_error("invalid_draft", prepare_draft, replace(draft, items=(invalid,)))
        for field in ("action", "standard", "pass_criteria", "result_requirement"):
            changed = replace(item, steps=(step, replace(step, **{field: "  "})))
            with self.assertRaises(ValidationError) as error:
                prepare_draft(replace(draft, items=(changed,)))
            self.assertIn(f"items[0].steps[1].{field}", str(error.exception))
        for invalid in (None, replace(draft, catalog_id=str(self.catalog_a.pk)), replace(draft, name=1)):
            self.assert_error("invalid_draft", prepare_draft, invalid)
        self.assert_error("catalog_unapproved", prepare_draft, replace(draft, catalog_id=uuid4()))
