from dataclasses import replace
from unittest import skipUnless

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TransactionTestCase

from apps.maintenance.models import TemplateVersion
from apps.maintenance.template_versions import create_template, revise_template
from apps.maintenance.tests.catalog_fixtures import race
from apps.maintenance.tests.test_template_versions import TemplateFixture


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrency")
class TemplateRevisionRaces(TemplateFixture, TransactionTestCase):
    def compete(self, names):
        self.approve(self.catalog_a)
        first = create_template(self.draft, actor=self.actor)

        def save(name):
            one, two = self.draft.items
            draft = replace(self.draft, name=name, items=(replace(one, acceptance=name), two))
            try:
                revise_template(first.template_id, draft, expected_number=1, actor=self.actor)
            except ValidationError as error:
                return error.code
            return "saved"

        outcomes = race(lambda: save(names[0]), lambda: save(names[1]))
        self.assertCountEqual(outcomes, ["saved", "template_conflict"])
        self.assertEqual(TemplateVersion.objects.count(), 2)
        winner = TemplateVersion.objects.get(template_id=first.template_id, number=2)
        self.assertEqual(winner.name, names[outcomes.index("saved")])
        self.assertEqual(winner.items.count(), 2)
        item = winner.items.get(position=1)
        self.assertEqual(item.acceptance, winner.name)
        self.assertEqual(item.steps.count(), 2)

    def test_same_content(self):
        self.compete(("相同", "相同"))

    def test_different_content(self):
        self.compete(("草稿甲", "草稿乙"))
