from dataclasses import replace
from unittest.mock import Mock

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.test import TestCase

from apps.maintenance.asset_plan_readiness import _read_once, read_plan_readiness
from apps.maintenance.readiness_consistency import _checked_read, _coordinates
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.test_exemption_writes import ExemptionFixture
from apps.maintenance.tests.test_trigger_writes import WriteFixture


class ConsistencyTests(WriteFixture, TestCase):
    def change_after_read(self, write, asset=None, *, damaged=False):
        pk = (asset or self.asset).pk

        def changing(asset_id):
            result = _read_once(asset_id)
            if read.call_count == 1:
                write()
                if damaged:
                    return replace(result, state="无法核实", config_number=None)
            return result

        read = Mock(side_effect=changing)
        r = _checked_read(pk, read)
        self.assertEqual((read.call_count, r), (2, _read_once(pk)))
        return r

    def test_retry_then_stable(self):
        r = self.change_after_read(self.write)
        self.assertEqual(r.config_number, 1)

    def test_retry_interim_damage(self):
        r = self.change_after_read(lambda: self.applicable(self.o, expected=1), damaged=True)
        self.assertEqual((r.review_number, r.operator, r.state), (2, "判断已齐", "仍需补录"))

    def test_never_stable(self):
        def mutate(pk):
            report = _read_once(pk)
            self.asset.name += "甲"
            self.asset.save()
            return report

        read = Mock(side_effect=mutate)
        with self.assertRaises(ValidationError) as caught:
            _checked_read(self.asset.pk, read)
        self.assertEqual((caught.exception.code, read.call_count), ("readiness_changed", 2))

    def test_intermediate_report_must_match(self):
        real = _read_once(self.asset.pk)
        for stale in (replace(real, asset=replace(real.asset, name="临时")),
                      replace(real, review_number=0), replace(real, config_number=1),
                      replace(real, inspection_number=1),
                      replace(real, exemption_number=1), replace(real, round_no=999),
                      replace(real, templates=(replace(real.templates[0], current_number=99),))):
            with self.subTest(stale=stale):
                read = Mock(side_effect=[stale, real])
                self.assertEqual(_checked_read(self.asset.pk, read), real)
                self.assertEqual(read.call_count, 2)

    def test_no_draft_to_first(self):
        other = self.make_asset("Other")
        r = self.change_after_read(lambda: self.save(self.both, asset_id=other.pk), other)
        self.assertEqual(r.draft_number, 1)

    def test_new_draft(self):
        r = self.change_after_read(lambda: self.save(self.both, expected_number=1))
        self.assertEqual((r.draft_number, r.review_number), (2, 0))

    def test_effective_change_only(self):
        before = _coordinates(self.asset.pk)
        copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
        self.submit(2)
        self.assertEqual(_coordinates(self.asset.pk), before)
        r = self.change_after_read(lambda: self.resolve(2))
        self.assertEqual(r.state, "须重选")

    def test_outer_transaction(self):
        def isolation():
            with connection.cursor() as cursor:
                cursor.execute("SHOW transaction_isolation" if connection.vendor == "postgresql"
                               else "PRAGMA read_uncommitted")
                return cursor.fetchone()[0]

        original_name = self.asset.name
        with transaction.atomic():
            self.asset.name = "暂存改动"
            self.asset.save()
            isolation_before = isolation()
            self.assertEqual(read_plan_readiness(self.asset.pk).asset.name, self.asset.name)
            isolation_after = isolation()
            transaction.set_rollback(True)
        self.asset.refresh_from_db()
        self.assertEqual((isolation_after, self.asset.name), (isolation_before, original_name))


class ExemptionConsistencyTests(ExemptionFixture, TestCase):
    def test_exemption_changes_coordinates(self):
        before = _coordinates(self.asset.pk)
        self.write()
        self.assertNotEqual(before, _coordinates(self.asset.pk))
