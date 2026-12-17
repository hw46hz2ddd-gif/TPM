from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.maintenance.catalog_comparison import compare_catalog_versions, load_snapshots
from apps.maintenance.catalog_identity import identity_cases
from apps.maintenance.catalog_versions import register_catalog
from apps.maintenance.models import CatalogItem
from apps.maintenance.tests.test_catalog_comparison import workbook_bytes


class IdentityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor = get_user_model().objects.create_user(username="engineer")

    def register(self, *rows, monthly=()):
        data = workbook_bytes([(key, desc, "Operator") for key, desc in rows], monthly=monthly)
        return register_catalog(data, filename="test.xlsx", source_ref="test", actor=self.actor)

    def test_duplicate_coordinate(self):
        old = self.register(("A", "清洁"))
        new = self.register(("A", "清洁"), ("B", "检查"))
        self.assertEqual(len(compare_catalog_versions(old.pk, new.pk).added), 1)
        CatalogItem._writer.filter(version=new, task_id="B").update(source_row_number=2)
        with self.assertRaises(ValidationError) as error:
            compare_catalog_versions(old.pk, new.pk)
        self.assertEqual(error.exception.code, "catalog_inconsistent")

    def test_returned_and_renumbered(self):
        versions = [self.register(row).pk for row in (("M1", "清洁"), ("A1", "检查油位"), ("m1", "检查油位"))]
        with self.assertNumQueries(2):
            snapshots = load_snapshots(set(versions))
        v1, v2, v3 = (snapshots[pk] for pk in versions)
        same, group = identity_cases(7, (v1, v2), v3)
        self.assertEqual((same.kind, same.reasons), ("same_id", ("returned", "description_changed")))
        self.assertEqual(same.before, (v1["m1"],))
        self.assertEqual(same.before[0].version.id, versions[0])
        self.assertEqual((group.kind, group.before, group.after), ("renumber", (v2["a1"],), (v3["m1"],)))
        self.assertNotEqual(same.key, identity_cases(8, (v1, v2), v3)[0].key)

    def test_complete_groups(self):
        old = self.register(("A2", "油位"), ("A1", "油位"), ("C", "油压"), ("E", "温度"))
        second = self.register(("A1", "油位"), ("C", "油压"), ("E", "温度"))
        new = self.register(("B2", "油位"), ("D", "油压。"), ("F", "温度"),
                            monthly=[("B1", "油位", "Maintenance")])
        snapshots = load_snapshots({old.pk, second.pk, new.pk})
        oil, temp = identity_cases(10, (snapshots[old.pk], snapshots[second.pk]), snapshots[new.pk])
        self.assertEqual([(r.item.task_id, r.version.id) for r in oil.before], [("A1", second.pk), ("A2", old.pk)])
        self.assertEqual([r.item.task_id for r in oil.after], ["B1", "B2"])
        self.assertEqual([r.item.task_id for r in temp.after], ["F"])

    def test_no_identity_change(self):
        old = self.register(("001", "清洁"), ("A1", "检查"))
        new = self.register(("1", "清洁"), monthly=[("a1", "检查", "Maintenance")])
        snapshots = load_snapshots({old.pk, new.pk})
        self.assertEqual(identity_cases(1, (), snapshots[old.pk]), ())
        group, = identity_cases(2, (snapshots[old.pk],), snapshots[new.pk])
        self.assertEqual((group.kind, group.before[0].item.task_id, group.after[0].item.task_id),
                         ("renumber", "001", "1"))
