from dataclasses import FrozenInstanceError, replace
from unittest.mock import patch
from uuid import uuid4

from django.apps import apps
from django.db import DatabaseError, connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.assets.models import Asset
from apps.maintenance.asset_plan_selection import TemplateChoice, preview_asset_selection
from apps.maintenance.models import CatalogDecision, TemplateReview, TemplateStep
from apps.maintenance.selection_comparison import compare_selections
from apps.maintenance.template_reviews import copy_template_draft, decide_template, effective_template, submit_template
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

    def test_invalid_template_id_still_reports_each_independent_input_error(self):
        invalid = TemplateChoice("bad", 0, (False, self.daily, self.daily))
        missing = TemplateChoice([], -1)
        result = self.preview(invalid, missing, self.choice)
        self.blocked(result, "invalid_selection")
        self.assertEqual([(i.code, i.path, i.first_path) for i in result.issues], [
            ("invalid_selection", "templates[0].template_id", None),
            ("invalid_selection", "templates[0].number", None),
            ("invalid_selection", "templates[0].item_ids[0]", None),
            ("duplicate_item", "templates[0].item_ids[2]", "templates[0].item_ids[1]"),
            ("invalid_selection", "templates[1].template_id", None),
            ("invalid_selection", "templates[1].number", None),
            ("invalid_selection", "templates[1].item_ids", None),
        ])
        self.assertTrue(all(i.template_id is None for i in result.issues))
        self.assertEqual(result.groups[0].reference.template_id, self.key)
        self.assertEqual(result.warnings, ())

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
        stale = self.preview(self.choice)
        self.blocked(stale, "template_changed")
        self.assertEqual(stale.issues[0].item_paths, ("templates[0].item_ids[0]",))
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
        selected = replace(self.choice, item_ids=(self.weekly, self.daily))
        choices = (selected, TemplateChoice(uuid4(), 1, ()), TemplateChoice(uuid4(), 1, (self.daily,)))
        for catalog_id in (None, self.catalog_a.pk):
            with self.subTest(catalog_id=catalog_id), patch(
                "apps.maintenance.asset_plan_selection.effective_template"
            ) as read:
                result = preview_asset_selection(self.asset.pk, catalog_id=catalog_id, templates=choices)
                self.blocked(result, "catalog_unapproved")
                self.assertEqual(result.issues[0].item_paths, (
                    "templates[0].item_ids[0]", "templates[0].item_ids[1]", "templates[2].item_ids[0]",
                ))
                self.assertEqual((result.groups, result.warnings), ((), ()))
                read.assert_not_called()

    def test_operator_only_and_other_cadence(self):
        other = self.catalog_a.items.get(task_id="O-1").pk
        item = replace(self.draft.items[1], catalog_item_id=other)
        choice = self.publish(replace(self.draft, items=(item,)), other)
        result = self.preview(choice)
        self.assertTrue(result.is_valid)
        self.assertEqual((result.counts.operator, result.counts.maintenance), (1, 0))
        self.assertEqual(result.items[0].source.item.cadence, "other")
        self.assertEqual([w.code for w in result.warnings], ["cadence_required"])


class SelectionComparisonTests(SelectionFixture, TestCase):
    def changed_standard(self, *ids):
        weekly, daily = self.draft.items
        before, after = weekly.steps
        changed = replace(weekly, steps=(replace(before, standard="刻线 B"), after))
        return self.publish(replace(self.draft, items=(changed, daily)), *ids)

    def test_unchecked_source_only_explains_differences(self):
        other = self.changed_standard(self.daily)
        result = self.preview(other, self.choice)
        self.assertTrue(result.is_valid)
        self.assertEqual((result.counts.operator, result.counts.maintenance), (1, 1))
        self.assertEqual([g.task_key for g in result.groups], ["001", "strasse"])
        daily, weekly = result.groups
        self.assertEqual([g.reference for g in result.groups], list(result.items))
        self.assertEqual(weekly.reference.template_id, self.key)
        self.assertEqual([e.row.selected for e in weekly.entries], [False, True])
        self.assertEqual([e.row.name for e in weekly.entries], ["例行检查", "例行检查"])
        self.assertEqual([e.row.template_id for e in weekly.entries], [other.template_id, self.key])
        change, = weekly.entries[0].differences
        self.assertEqual((change.path, change.reference, change.other), ("steps[1].standard", "参照刻线", "刻线 B"))
        self.assertEqual(daily.entries[1].differences, ())
        self.assertEqual([(w.task_key, w.code) for w in result.warnings],
                         [("001", "alternative_identical"), ("strasse", "alternative_differs")])
        with self.assertRaises(FrozenInstanceError):
            change.other = "覆盖"
        with self.assertRaises(FrozenInstanceError):
            weekly.reference.steps[0].standard = "覆盖"

    def test_unselected_third_source_does_not_change_duplicate_category(self):
        different = self.changed_standard()
        same = self.publish(replace(self.draft, source_ref="图纸", source_version="不同版本"), self.weekly)
        result = self.preview(different, same, self.choice)
        self.blocked(result, "duplicate_task")
        self.assertEqual([i.code for i in result.issues], ["duplicate_task"])
        group, = result.groups
        self.assertEqual(group.reference.template_id, same.template_id)
        self.assertEqual([e.row.selected for e in group.entries], [False, True, True])
        self.assertEqual([w.code for w in result.warnings], ["alternative_differs"])
        single = self.preview(different, replace(same, item_ids=()), self.choice)
        self.assertTrue(single.is_valid)
        self.assertEqual([w.code for w in single.warnings], ["alternative_differs", "alternative_identical"])
        self.assertEqual(single.counts.maintenance, 1)
        triple = self.preview(same, self.choice, replace(different, item_ids=(self.weekly,)))
        self.assertEqual([i.code for i in triple.issues], ["requirements_conflict"])
        self.assertEqual(len(triple.groups[0].entries), 3)

    def test_selected_step_changes_block_every_item(self):
        other = self.changed_standard(self.daily, self.weekly)
        result = self.preview(self.choice, other)
        self.blocked(result, "requirements_conflict")
        conflict, = result.issues
        self.assertEqual((conflict.task_key, conflict.path, conflict.first_path),
                         ("strasse", "templates[1].item_ids[1]", "templates[0].item_ids[0]"))
        self.assertEqual([g.task_key for g in result.groups], ["strasse", "001"])
        self.assertTrue(result.groups[1].reference.selected)
        corrected = self.preview(replace(self.choice, item_ids=()), other)
        self.assertTrue(corrected.is_valid)
        self.assertEqual(corrected.items[0].steps[0].standard, "刻线 B")
        self.assertEqual(corrected, self.preview(replace(self.choice, item_ids=()), other))

    def test_every_requirement_records_both_values_and_missing_steps(self):
        weekly = self.draft.items[0]
        first, last = weekly.steps
        cases = [
            (replace(weekly, acceptance="验收 B"), "acceptance", "复核结果", "验收 B"),
            (replace(weekly, steps=(last, first)), "steps[2].action", "查看窗口", "读数"),
            (replace(weekly, steps=(first,)), "steps[2].standard", "示例图", None),
            (replace(weekly, steps=(first, last, first)), "steps[3].action", None, "读数"),
        ]
        for field in ("action", "standard", "pass_criteria", "result_requirement"):
            altered = replace(first, **{field: "修订值"})
            cases.append((replace(weekly, steps=(altered, last)), f"steps[1].{field}",
                          getattr(first, field).strip(), "修订值"))
        for item, path, old, new in cases:
            with self.subTest(field=path):
                other = self.publish(replace(self.draft, items=(item,)), self.weekly)
                result = self.preview(self.choice, other)
                self.blocked(result, "requirements_conflict")
                differences = result.groups[0].entries[1].differences
                self.assertIn((path, old, new), [(d.path, d.reference, d.other) for d in differences])

    def test_distinct_leading_zeros_and_unchecked_groups_are_omitted(self):
        catalog = self.catalog(("001", "读数"), ("1", "读数"))
        self.approve(catalog)
        draft = self.content(catalog)
        extra = replace(draft.items[1], catalog_item_id=catalog.items.get(task_id="1").pk)
        both = self.publish(replace(draft, items=(*draft.items, extra)),
                            extra.catalog_item_id, draft.items[1].catalog_item_id)
        result = preview_asset_selection(self.asset.pk, catalog_id=catalog.pk, templates=(both,))
        self.assertTrue(result.is_valid)
        self.assertEqual([g.task_key for g in result.groups], ["001", "1"])
        self.assertEqual((result.counts.operator, result.counts.maintenance), (2, 0))
        self.assertEqual(result.warnings, ())

    def test_canonical_keys_preserve_display_text(self):
        row, = self.preview(self.choice).items
        item = replace(row.source.item, task_id=" STRASSE ")
        other = replace(row, source=replace(row.source, item=item), template_id=uuid4(), selection_index=None)
        group, = compare_selections((other, row))
        self.assertEqual(group.task_key, "strasse")
        self.assertEqual([e.row.source.item.task_id for e in group.entries], [" STRASSE ", "Straße"])

    def test_unrelated_error_does_not_hide_verifiable_conflict(self):
        other = self.changed_standard(self.weekly)
        missing = TemplateChoice(uuid4(), 1, (self.daily,))
        result = self.preview(self.choice, other, missing)
        self.blocked(result, "template_not_found")
        self.assertEqual([i.code for i in result.issues], ["template_not_found", "requirements_conflict"])
        self.assertEqual(len(result.groups[0].entries), 2)


class SelectionQueryTests(SelectionFixture, TestCase):
    @staticmethod
    def business_rows():
        return {
            model._meta.label: list(model.objects.order_by("pk").values())
            for model in apps.get_models() if model._meta.app_label in ("assets", "maintenance", "workorders")
        }

    def test_read_only_query_count(self):
        weekly, daily = self.draft.items
        small = self.publish(replace(self.draft, items=(daily,)), self.daily)
        extra = replace(daily, catalog_item_id=self.catalog_a.items.get(task_id="M-1").pk, steps=daily.steps * 8)
        large = self.publish(replace(self.draft, items=(weekly, daily, extra)), self.weekly, self.daily,
                             extra.catalog_item_id)
        before = self.business_rows()

        def capture(choice):
            with CaptureQueriesContext(connection) as queries:
                result = self.preview(choice)
            self.assertTrue(result.is_valid)
            self.assertEqual(len(result.items), len(choice.item_ids))
            self.assertGreater(len(queries), 0)
            for query in queries:
                sql = query["sql"].strip().upper()
                self.assertTrue(sql.startswith("SELECT "), sql)
                self.assertNotIn("FOR UPDATE", sql)
                self.assertNotIn("FOR NO KEY UPDATE", sql)
            return len(queries)

        self.assertEqual(capture(small), capture(large))
        self.assertEqual(before, self.business_rows())

    def test_one_snapshot_per_template_and_one_final_query(self):
        other = self.publish(self.draft)
        with patch("apps.maintenance.asset_plan_selection.effective_template", wraps=effective_template) as read:
            with CaptureQueriesContext(connection) as queries:
                result = self.preview(self.choice, other, self.choice)
        self.blocked(result, "duplicate_template")
        self.assertEqual(read.call_count, 2)
        final_sql = queries[-1]["sql"].lower().replace("-", "")
        self.assertIn(TemplateReview._meta.db_table, final_sql)
        for key in (self.key, other.template_id):
            self.assertIn(key.hex, final_sql)

    def test_database_errors_propagate_even_for_comparisons(self):
        other = self.publish(self.draft)
        failure = DatabaseError("模拟连接中断")
        with patch("apps.maintenance.asset_plan_selection.effective_template",
                   side_effect=[effective_template(self.key), failure]):
            with self.assertRaises(DatabaseError) as raised:
                self.preview(self.choice, other)
        self.assertIs(raised.exception, failure)
