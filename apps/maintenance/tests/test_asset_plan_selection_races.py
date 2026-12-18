from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest import skipUnless
from unittest.mock import patch

from django.db import connection, connections
from django.test import TransactionTestCase

from apps.maintenance.template_reviews import copy_template_draft, effective_template
from apps.maintenance.tests.test_asset_plan_selection import SelectionFixture


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrency")
class SelectionRaces(SelectionFixture, TransactionTestCase):
    def approve_on_second_connection(self):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '3s'")
                cursor.execute("SET statement_timeout = '5s'")
                cursor.execute("SELECT pg_backend_pid()")
                pid, = cursor.fetchone()
            self.resolve(2)
            return pid
        finally:
            connections.close_all()

    def preview_during_approval(self, selected):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="修订")
        self.submit(2)
        first = replace(self.choice, item_ids=(self.weekly, self.daily) if selected else ())
        weekly, daily = self.draft.items
        changed = replace(weekly, acceptance="另一验收要求")
        last = self.publish(replace(self.draft, items=(changed, daily)), self.daily if selected else self.weekly)
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_backend_pid()")
            main_pid, = cursor.fetchone()

        def load(key):
            snapshot = effective_template(key)
            if key == last.template_id:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    pid = pool.submit(self.approve_on_second_connection).result(timeout=10)
                    self.assertNotEqual(main_pid, pid)
            return snapshot

        with patch("apps.maintenance.asset_plan_selection.effective_template", side_effect=load) as read:
            result = self.preview(first, last)
        self.assertEqual(read.call_count, 2)
        self.assertEqual(effective_template(self.key).number, 2)
        return result

    def test_selected_replaced_before_final_check(self):
        result = self.preview_during_approval(selected=True)
        self.blocked(result, "template_changed")
        issue, = result.issues
        self.assertEqual((issue.path, issue.template_id), ("templates[0]", self.key))
        self.assertEqual(issue.item_paths, ("templates[0].item_ids[0]", "templates[0].item_ids[1]"))
        self.assertEqual([g.task_key for g in result.groups], ["001"])
        self.assertEqual(result.warnings, ())

    def test_comparison_replaced_before_final_check(self):
        result = self.preview_during_approval(selected=False)
        self.assertTrue(result.is_valid)
        self.assertEqual([(w.code, w.template_id) for w in result.warnings], [("template_changed", self.key)])
        self.assertEqual(len(result.groups[0].entries), 1)
        self.assertEqual(result.items[0].acceptance, "另一验收要求")
