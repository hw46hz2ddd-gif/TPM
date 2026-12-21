from dataclasses import replace
from uuid import uuid4

from django.test import SimpleTestCase

from apps.maintenance.asset_plan_selection import AssetRef
from apps.maintenance.legacy_assets import assign_assets
from apps.maintenance.legacy_duplicates import find_duplicates
from apps.maintenance.legacy_rows import prepare_rows
from apps.maintenance.legacy_rules import assess_legacy
from apps.maintenance.tests.test_legacy_rows import ROW
from apps.maintenance.tests.test_trigger_rules import FIRST


class DuplicateTests(SimpleTestCase):
    def groups(self, *changes):
        raw = tuple(replace(ROW, source_ref=f"{i}.xlsx", **kwargs) for i, kwargs in enumerate(changes))
        rows = prepare_rows(uuid4(), raw)
        assets = {k: AssetRef(uuid4(), k, "同名") for k in ("a", "b")}
        self.params = {r.position: assess_legacy(r) for r in rows}
        return find_duplicates(assign_assets(rows, assets), self.params)

    def runtime(self, *extra):
        entries = (dict(unit="hours", threshold=20), dict(sampled_at=FIRST), dict(unit="hours", baseline=0), *extra)
        group, = self.groups(*(dict(cadence="Other", parameters=dict(rule="runtime", **v)) for v in entries))
        return group

    def test_identical(self):
        group, = self.groups({}, {"asset_code": "B"}, {"task_id": "Straße"})
        self.assertEqual((group.positions, group.conflicts), ((1, 3), ()))

    def test_complementary(self):
        group = self.runtime()
        self.assertEqual((group.positions, group.conflicts, dict(self.params[3].values)["baseline"]),
                         ((1, 2, 3), (), 0))
        self.assertIn("baseline", self.params[1].missing)
        self.assertIn("threshold", self.params[3].missing)

    def test_contradiction(self):
        issue, = self.runtime(dict(unit="hours", baseline=5)).conflicts
        self.assertEqual((issue.path, issue.related), ("parameters.baseline", (3, 4)))

    def test_wording(self):
        group, = self.groups({}, {"period_text": "不同原文"})
        self.assertEqual([i.path for i in group.conflicts], ["period_text"])

    def test_independent_conflicts(self):
        group, = self.groups({"reference": "1"}, {"responsible": "operator"},
                             {"reference": "2", "description_cn": "其他", "cadence": "daily"})
        self.assertEqual({i.path: i.related for i in group.conflicts},
                         {"reference": (1, 3), "responsible": (1, 2, 3), "description_cn": (1, 2, 3),
                          "cadence": (1, 2, 3), "parameters.frequency": (1, 2, 3)})

    def test_unmatched(self):
        groups = self.groups({"task_id": None}, {"task_id": "unknown"}, {"task_id": ""},
                             {"asset_code": "X"}, {"task_id": "UNKNOWN"}, {"asset_code": "X"},
                             {"task_id": "different"})
        self.assertEqual([g.task_key for g in groups], ["unknown"])
