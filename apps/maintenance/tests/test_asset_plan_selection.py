from dataclasses import replace
from uuid import uuid4

from django.test import TestCase

from apps.assets.models import Asset
from apps.maintenance.asset_plan_selection import TemplateChoice, preview_asset_selection
from apps.maintenance.models import CatalogDecision, TemplateReview, TemplateStep
from apps.maintenance.template_reviews import copy_template_draft, decide_template, submit_template
from apps.maintenance.template_versions import create_template
from apps.maintenance.tests.test_template_reviews import ReviewFixture


class SelectionFixture(ReviewFixture):
    def setUp(self):
        super().setUp()
        self.submit()
        self.resolve()
        self.asset = self.make_asset("A")
        self.weekly, self.daily = (item.catalog_item_id for item in self.draft.items)
        self.choice = TemplateChoice(self.key, 1, (self.weekly,))

    @staticmethod
    def make_asset(code):
        return Asset.objects.create(asset_code=code, name="测试机", model="示例", location="车间",
                                    commissioning_year=2020, owner_name="甲")

    def publish(self, draft, *ids):
        key = create_template(draft, actor=self.actor).template_id
        submit_template(key, number=1, actor=self.actor, reference="送审")
        decide_template(key, number=1, actor=self.actor, reason="通过", reference="核准", passed=True)
        return TemplateChoice(key, 1, ids)

    def preview(self, *choices):
        return preview_asset_selection(self.asset.pk, catalog_id=self.catalog_a.pk, templates=choices)

    def blocked(self, result, code):
        self.assertFalse(result.is_valid)
        self.assertIn(code, [issue.code for issue in result.issues])
        self.assertEqual((result.items, result.counts), ((), None))

    def unavailable(self, choice, code):
        self.blocked(self.preview(self.choice, choice), code)
        result = self.preview(self.choice, replace(choice, item_ids=()))
        self.assertTrue(result.is_valid)
        self.assertEqual([(w.code, w.template_id) for w in result.warnings], [(code, choice.template_id)])
        self.assertEqual(result.items, self.preview(self.choice).items)


class SelectionSourceTests(SelectionFixture, TestCase):
    def test_asset_identity_and_template_order(self):
        second = self.make_asset("B")
        ids = [self.daily, self.weekly]
        choice = replace(self.choice, item_ids=ids)
        result = preview_asset_selection(self.asset.pk, catalog_id=self.catalog_a.pk, templates=[choice])
        ids.clear()
        self.assertTrue(result.is_valid)
        self.assertEqual((result.asset.id, result.asset.asset_code, result.asset.name), (self.asset.pk, "A", "测试机"))
        self.assertEqual([row.source.item.task_id for row in result.items], ["Straße", "001"])
        self.assertEqual([row.selection_index for row in result.items], [1, 0])
        row = result.items[0]
        self.assertEqual((row.template_id, row.name, row.number, row.position), (self.key, "例行检查", 1, 1))
        self.assertEqual((row.source_ref, row.source_version, row.acceptance), ("手册", "V1", "复核结果"))
        self.assertEqual((row.source.id, row.steps[1].action), (self.weekly, "查看窗口"))
        self.assertEqual((row.source.item.sheet_name, row.source.item.source_row_number), ("Checklist - Weekly", 2))
        self.assertEqual(result.catalog.id, self.catalog_a.pk)
        self.assertEqual(result.catalog.identity.sha256, self.catalog_a.sha256)
        self.assertEqual(result.catalog.identity.parser_version, self.catalog_a.parser_version)
        self.assertEqual(result.catalog.round_no, 1)
        other = preview_asset_selection(second.pk, catalog_id=self.catalog_a.pk,
                                        templates=(replace(self.choice, item_ids=(self.daily,)),))
        self.assertEqual((other.asset.id, other.items), (second.pk, (replace(result.items[1], selection_index=0),)))
        self.asset.asset_code = "A2"
        self.asset.save()
        again = self.preview(self.choice)
        self.assertEqual((again.asset.id, again.asset.asset_code), (self.asset.pk, "A2"))
        self.assertEqual(again, self.preview(self.choice))

    def test_identifiers_and_input_shapes_are_strict(self):
        for key in (None, str(self.asset.pk), uuid4()):
            self.blocked(preview_asset_selection(key, catalog_id=self.catalog_a.pk, templates=(self.choice,)),
                         "asset_not_found")
        for key in (None, str(self.catalog_a.pk), uuid4()):
            self.blocked(preview_asset_selection(self.asset.pk, catalog_id=key, templates=(self.choice,)),
                         "catalog_unapproved")
        for value in (None, "x", {self.choice}, [None], [dict(template_id=self.key)]):
            self.blocked(preview_asset_selection(self.asset.pk, catalog_id=self.catalog_a.pk, templates=value),
                         "invalid_selection")
        for bad in (None, str(self.key), 1, []):
            self.blocked(self.preview(replace(self.choice, template_id=bad, item_ids=())), "invalid_selection")
        for bad in (True, False, 0, -1, "1", 1.0, None, []):
            self.blocked(self.preview(replace(self.choice, number=bad, item_ids=())), "invalid_selection")
            self.blocked(self.preview(replace(self.choice, item_ids=(bad,))), "invalid_selection")

    def test_missing_selection_is_not_comparison(self):
        self.blocked(self.preview(), "empty_selection")
        self.blocked(self.preview(replace(self.choice, item_ids=[])), "empty_selection")
        for invalid in (None, "1", {}, {self.daily}):
            self.blocked(self.preview(self.choice, TemplateChoice(uuid4(), 1, invalid)), "invalid_selection")
        self.unavailable(TemplateChoice(uuid4(), 1, (self.daily,)), "template_not_found")

    def test_collect_independent_errors_without_partial_success(self):
        outside = self.catalog_a.items.get(task_id="M-1").pk
        missing = TemplateChoice(uuid4(), 1, (self.daily,))
        invalid = replace(self.choice, item_ids=(self.weekly, self.weekly, outside, True))
        result = self.preview(invalid, missing, self.choice)
        self.blocked(result, "unknown_item")
        self.assertEqual([(i.code, i.path, i.first_path) for i in result.issues], [
            ("duplicate_item", "templates[0].item_ids[1]", "templates[0].item_ids[0]"),
            ("invalid_selection", "templates[0].item_ids[3]", None),
            ("unknown_item", "templates[0].item_ids[2]", None),
            ("template_not_found", "templates[1]", None),
            ("duplicate_template", "templates[2]", "templates[0]"),
        ])
        self.assertEqual(result, self.preview(invalid, missing, self.choice))
        self.assertTrue(self.preview(self.choice).is_valid)

    def test_other_catalog_and_template_membership(self):
        other = self.catalog(("001", "读数"), ("1", "核对"))
        self.approve(other)
        foreign = other.items.get(task_id="001").pk
        self.unavailable(self.publish(self.content(other), foreign), "catalog_mismatch")
        self.blocked(self.preview(replace(self.choice, item_ids=(foreign,))), "unknown_item")
        weekly_only = replace(self.draft, items=self.draft.items[:1])
        self.blocked(self.preview(self.publish(weekly_only, self.daily)), "unknown_item")
        self.assertTrue(self.preview(self.choice).is_valid)

    def test_only_effective_version_is_selectable(self):
        draft = create_template(self.draft, actor=self.actor)
        self.unavailable(TemplateChoice(draft.template_id, 1, (self.daily,)), "template_not_effective")
        copy_template_draft(self.key, number=1, actor=self.actor, reason="修订")
        v2 = replace(self.choice, number=2)
        for state in ("draft", "pending", "rejected"):
            if state == "pending":
                self.submit(2)
            if state == "rejected":
                self.resolve(2, passed=False)
            self.assertTrue(self.preview(self.choice).is_valid)
            self.blocked(self.preview(v2), "template_changed")
        copy_template_draft(self.key, number=2, actor=self.actor, reason="重提")
        self.submit(3)
        self.resolve(3)
        self.blocked(self.preview(self.choice), "template_changed")
        self.assertEqual(self.preview(replace(self.choice, number=3)).items[0].number, 3)

    def test_damaged_unselected_step_invalidates_its_entire_template(self):
        other = self.publish(self.draft, self.daily)
        TemplateStep._writer.filter(item__version__template_id=other.template_id, item__position=1).update(standard="")
        self.unavailable(other, "template_inconsistent")

    def test_broken_approval_chain_is_not_usable(self):
        other = self.publish(self.draft, self.daily)
        copy_template_draft(other.template_id, number=1, actor=self.actor, reason="修订")
        submit_template(other.template_id, number=2, actor=self.actor, reference="送审")
        decide_template(other.template_id, number=2, actor=self.actor, reason="通过", reference="核准", passed=True)
        TemplateReview._writer.filter(template_id=other.template_id, status="effective").update(baseline=None)
        self.unavailable(replace(other, number=2), "template_inconsistent")

    def test_missing_catalog_decision_blocks_preview(self):
        CatalogDecision._writer.filter(stage="business").delete()
        self.blocked(self.preview(self.choice), "catalog_unapproved")

    def test_operator_only_and_other_cadence(self):
        other = self.catalog_a.items.get(task_id="O-1").pk
        item = replace(self.draft.items[1], catalog_item_id=other)
        choice = self.publish(replace(self.draft, items=(item,)), other)
        result = self.preview(choice)
        self.assertTrue(result.is_valid)
        self.assertEqual((result.counts.operator, result.counts.maintenance), (1, 0))
        self.assertEqual(result.items[0].source.item.cadence, "other")
        self.assertEqual([w.code for w in result.warnings], ["cadence_required"])
