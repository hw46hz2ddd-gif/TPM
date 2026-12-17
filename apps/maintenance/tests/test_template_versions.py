from dataclasses import FrozenInstanceError, replace
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.maintenance.models import (
    CatalogDecision, CatalogItem, MaintenanceTemplate, TemplateItem, TemplateStep, TemplateVersion,
)
from apps.maintenance.template_drafts import ItemDraft, StepDraft, TemplateDraft, prepare_draft
from apps.maintenance.template_versions import create_template, read_template, revise_template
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


class CreateTemplateTests(TemplateFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.review = self.approve_second_round()

    def test_create_independent_templates(self):
        first = create_template(self.draft, actor=self.actor)
        second = create_template(self.draft, actor=self.actor)
        self.assertNotEqual(first.template_id, second.template_id)
        self.assertEqual(first.number, 1)
        self.assertEqual(first.review_id, self.review.pk)
        self.assertEqual(first.catalog_id, self.catalog_a.pk)
        self.assertEqual(first.created_by, self.actor)
        self.assertTrue(timezone.is_aware(first.created_at))
        self.assertEqual((first.name, first.scope, first.source_ref, first.source_version, first.reason),
                         ("例行检查", "示例机组", "手册", "V1", "首次编制"))
        self.assertEqual(first.item_count, 2)
        one, two = first.items.order_by("position")
        self.assertEqual((one.position, two.position, one.step_count, two.step_count), (1, 2, 2, 1))
        self.assertEqual((one.catalog_item.task_id, two.catalog_item.task_id), ("Straße", "001"))
        self.assertEqual(one.acceptance, "复核结果")
        self.assertEqual(list(one.steps.order_by("position").values_list("position", "action")),
                         [(1, "读数"), (2, "查看窗口")])
        self.assertEqual(two.steps.get().position, 1)

    def test_invalid_request_leaves_no_template(self):
        self.assert_error("invalid_actor", create_template, self.draft, actor=type(self.actor)())
        for draft in (replace(self.draft, items=()), replace(self.draft, catalog_id=uuid4())):
            with self.assertRaises(ValidationError):
                create_template(draft, actor=self.actor)
        self.assertFalse(MaintenanceTemplate.objects.exists())

    def test_failed_create_rolls_back(self):
        with patch.object(TemplateStep._writer, "bulk_create", side_effect=IntegrityError("steps")):
            with self.assertRaises(IntegrityError):
                create_template(self.draft, actor=self.actor)
        for model in (MaintenanceTemplate, TemplateVersion, TemplateItem, TemplateStep):
            self.assertEqual(model.objects.count(), 0)

    def test_history_is_protected(self):
        first = create_template(self.draft, actor=self.actor)
        item = first.items.first()
        for record in (first.template, first, item, item.steps.first()):
            manager = type(record).objects
            for action in (record.save, record.delete, manager.create, manager.all().delete,
                           lambda: manager.all().update(pk=1), lambda: manager.bulk_create([record])):
                with self.assertRaises(ValidationError):
                    action()
        with self.assertRaises(ProtectedError) as error:
            self.actor.delete()
        self.assertIn(first, error.exception.protected_objects)

    def test_database_order_counts_and_uniqueness(self):
        first = create_template(self.draft, actor=self.actor)
        left, right = first.items.order_by("position")
        step = left.steps.get(position=2)
        for obj, fields in (
            (first, {"number": 0}), (first, {"item_count": 0}),
            (left, {"step_count": 0}), (left, {"position": 0}),
            (left, {"catalog_item": right.catalog_item}), (left, {"position": 2}),
            (step, {"position": 0}), (step, {"position": 1}),
        ):
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                type(obj)._writer.filter(pk=obj.pk).update(**fields)
        first.pk = None
        with self.assertRaises(IntegrityError), transaction.atomic():
            TemplateVersion._writer.bulk_create([first])


class ReviseTemplateTests(TemplateFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.approve(self.catalog_a)
        self.first = create_template(self.draft, actor=self.actor)

    def revise(self, draft, number=1):
        return revise_template(self.first.template_id, draft, expected_number=number, actor=self.actor)

    def test_revision_keeps_first(self):
        first = self.first
        other = self.catalog(("001", "读数"), ("002", "观察轴承"))
        self.approve(other)
        self.assert_error("invalid_selection", self.revise, replace(self.draft, catalog_id=other.pk))
        new = self.content(other)
        second = self.revise(replace(new, name="修订", reason="重排", items=new.items[::-1]))
        self.assertEqual((first.number, second.number), (1, 2))
        self.assertEqual(second.template_id, first.template_id)
        self.assertEqual((second.name, second.catalog_id), ("修订", other.pk))
        self.assertEqual(second.items.get(position=1).catalog_item.task_id, "001")
        first.refresh_from_db()
        self.assertEqual((first.name, first.catalog_id), ("例行检查", self.catalog_a.pk))
        self.assertEqual(first.items.get(position=1).catalog_item.task_id, "Straße")

    def test_target_and_stale_save(self):
        for key in (None, str(self.first.template_id), uuid4()):
            self.assert_error("template_not_found", revise_template, key, self.draft,
                              expected_number=1, actor=self.actor)
        for invalid in (0, -1, True, 1.0, "1", None, 2):
            self.assert_error("template_conflict", self.revise, self.draft, invalid)
        self.assertEqual(self.revise(self.draft).number, 2)
        self.assert_error("template_conflict", self.revise, self.draft)
        self.assertEqual(TemplateVersion.objects.count(), 2)

    def test_edit_rolls_back(self):
        with patch.object(TemplateStep._writer, "bulk_create", side_effect=IntegrityError("steps")):
            with self.assertRaises(IntegrityError):
                self.revise(self.draft)
        self.assertEqual(TemplateVersion.objects.get(), self.first)
        self.assertEqual((TemplateItem.objects.count(), TemplateStep.objects.count()), (2, 3))


class ReadTemplateTests(TemplateFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.review = self.approve_second_round()
        self.first = create_template(self.draft, actor=self.actor)
        self.key = self.first.template_id

    def test_read_pinned_version(self):
        original = prepare_draft(self.draft)
        other = self.catalog(("001", "读数"), ("002", "观察轴承"))
        self.approve(other)
        revise_template(self.key, self.content(other), expected_number=1, actor=self.actor)
        saved = read_template(self.key, number=1)
        self.assertEqual(saved.prepared, original)
        self.assertEqual((saved.template_id, saved.number), (self.key, 1))
        self.assertEqual((saved.created_at, saved.created_by_id), (self.first.created_at, self.actor.pk))
        self.assertEqual((saved.prepared.review_id, saved.prepared.round_no), (self.review.pk, 2))
        first, second = saved.prepared.sources
        self.assertEqual((first.version.id, first.version.identity.sha256),
                         (self.catalog_a.pk, self.catalog_a.sha256))
        self.assertEqual(first.version.identity.parser_version, self.catalog_a.parser_version)
        self.assertEqual((first.item.responsible.value, second.item.responsible.value),
                         ("maintenance", "operator"))
        self.assertEqual((second.item.sheet_name, second.item.source_row_number), ("Checklist - Daily", 2))
        with self.assertRaises(FrozenInstanceError):
            saved.prepared.draft.items[0].steps[0].action = "改写"
        self.assertEqual(read_template(self.key).prepared.draft.catalog_id, other.pk)

    def test_read_latest(self):
        with CaptureQueriesContext(connection) as small:
            self.assertEqual(read_template(self.key).number, 1)
        one, two = self.draft.items
        more = replace(self.draft, items=(two, replace(one, steps=one.steps * 10)))
        revise_template(self.key, more, expected_number=1, actor=self.actor)
        with CaptureQueriesContext(connection) as large:
            latest = read_template(self.key)
        self.assertEqual(latest.number, 2)
        self.assertEqual(latest.prepared, prepare_draft(more))
        self.assertEqual(len(small), len(large))
        for query in large:
            self.assertTrue(query["sql"].lstrip().upper().startswith("SELECT"), query)

    def test_explicit_missing_target_never_falls_back(self):
        for key in (str(self.key), None, uuid4()):
            self.assert_error("template_not_found", read_template, key)
        for number in (2, -1, 0, True, "1", 1.0, 2**100):
            self.assert_error("template_not_found", read_template, self.key, number=number)

    def test_inconsistent_position_or_text(self):
        item = self.first.items.get(position=1)
        step = item.steps.get(position=1)
        for row, field, value in (
            (item, "position", 3), (step, "position", 3), (self.first, "scope", " "),
            (item, "acceptance", " 复核结果"), (step, "standard", ""),
        ):
            with self.subTest(field=field):
                target = type(row)._writer.filter(pk=row.pk)
                target.update(**{field: value})
                self.assert_error("template_inconsistent", read_template, self.key)
                target.update(**{field: getattr(row, field)})

    def test_missing_last_step(self):
        TemplateStep._writer.filter(item__version=self.first, position=2).delete()
        self.assert_error("template_inconsistent", read_template, self.key)

    def test_missing_last_item(self):
        item = self.first.items.get(position=2)
        TemplateStep._writer.filter(item=item).delete()
        TemplateItem._writer.filter(pk=item.pk).delete()
        self.assert_error("template_inconsistent", read_template, self.key)

    def test_mismatched_review_or_damaged_approval(self):
        version = TemplateVersion._writer.filter(pk=self.first.pk)
        version.update(review=self.catalog_a.reviews.get(round_no=1))
        self.assert_error("template_inconsistent", read_template, self.key)
        version.update(review=self.review)
        CatalogDecision._writer.filter(review=self.review, stage="business").update(reason="")
        self.assert_error("template_inconsistent", read_template, self.key)

    def test_wrong_catalog_row(self):
        other = self.catalog(("001", "读数"), ("002", "观察轴承"))
        self.approve(other)
        TemplateItem._writer.filter(version=self.first, position=2).update(
            catalog_item=other.items.get(task_id="001")
        )
        self.assert_error("template_inconsistent", read_template, self.key)
