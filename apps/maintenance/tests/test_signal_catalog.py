from dataclasses import replace
from importlib.util import find_spec

from django.test import SimpleTestCase

from ..signal_input import prepare_signals
from .signal_fixtures import sig01


class SignalCatalogTests(SimpleTestCase):
    def catalog(self, rows, **header):
        self.assertIsNotNone(find_spec("apps.maintenance.signal_catalog"))
        from ..signal_catalog import build_catalog

        return build_catalog(prepare_signals(replace(sig01(), rows=rows, **header)))

    def test_shared_signal_distinct_owners(self):
        first, _, other, *_ = sig01().rows
        catalog = self.catalog([first, replace(other, asset_code=" a ", task_id=" o01 ")])
        self.assertEqual(catalog.group_counts, (1, 1, 2, 0, 0, 0, 0))
        self.assertEqual(
            [(group.key, group.owner_key, group.rules[0].condition, group.rules[0].reset)
             for group in catalog.groups],
            [(("a", "T1", "轴承温度"), "m02", "高温报警", "人工复位"),
             (("a", "T1", "轴承温度"), "o01", "高温预警", "自动复位")],
        )

    def test_duplicates_and_remote_conflict(self):
        first, _, other, *_ = sig01().rows
        first = replace(first, reference="图纸第12页", sheet="轴承")
        duplicates = [
            first,
            replace(first, number=99, note="抄录"),
            replace(first, reference="图纸第13页", number=99),
        ]
        for asset_code in ("A", "B"):
            with self.subTest(asset_code=asset_code):
                rows = [replace(row, asset_code=asset_code) for row in duplicates]
                rows += [other, replace(rows[0], condition="高温预警", reset="自动复位")]
                catalog = self.catalog(rows)
                self.assertEqual(len(catalog.duplicates), 1)
                self.assertEqual(len(catalog.conflicts), 1)
                duplicate = catalog.duplicates[0]
                self.assertEqual(duplicate.positions, (1, 2, 3))
                self.assertEqual(
                    [(origin.reference, origin.sheet, origin.positions) for origin in duplicate.origins],
                    [("图纸第12页", "轴承", (1, 2)), ("图纸第13页", "轴承", (3,))],
                )
                conflict = catalog.conflicts[0]
                self.assertEqual(conflict.key, (asset_code.lower(), "T1", "轴承温度"))
                self.assertEqual(conflict.positions, (1, 2, 3, 5))
                self.assertEqual(conflict.conflicting_fields, ("condition", "reset"))
                self.assertEqual(catalog.problem_positions, (1, 2, 3, 5))
                reordered = self.catalog(list(reversed(rows)))
                self.assertEqual(reordered.group_counts, catalog.group_counts)
                self.assertEqual(reordered.row_counts, catalog.row_counts)
                self.assertEqual(reordered.conflicts[0].positions, (1, 3, 4, 5))

    def test_independent_trusted_fields(self):
        first = sig01().rows[0]
        for changes, fields, values, counts in (
            ({"condition": "高温预警", "reset": None}, ("condition",),
             (("高温报警", (1,)), ("高温预警", (2,))), (1, 1, 0, 0, 0)),
            ({"condition": None, "reset": "自动复位"}, ("reset",),
             (("人工复位", (1,)), ("自动复位", (2,))), (1, 1, 0, 0, 0)),
            ({"reset": None}, (), (), (1, 1, 0, 0, 0)),
            ({"condition": "高温预警", "source": None}, (), (), (1, 1, 0, 0, 0)),
            ({"condition": "高温预警", "task_id": " "}, (), (), (2, 0, 0, 1, 0)),
        ):
            with self.subTest(changes=changes):
                catalog = self.catalog([first, replace(first, **changes)])
                self.assertEqual(catalog.row_counts[1:3], (1, 1) if "source" in changes else (2, 0))
                self.assertEqual(catalog.row_counts[3:8], counts)
                self.assertEqual(catalog.group_counts[2], 1)
                self.assertEqual(catalog.group_counts[5], bool(fields))
                if fields:
                    conflict = catalog.conflicts[0]
                    self.assertEqual(conflict.conflicting_fields, fields)
                    evidence = catalog.groups[0].condition_values if fields == ("condition",) else catalog.groups[0].reset_values
                    self.assertEqual(evidence, values)
                    self.assertEqual(catalog.groups[0].rules[0].positions, (1,))
                    self.assertEqual(catalog.problem_positions, (1, 2))

    def test_mixed_origins(self):
        first = replace(sig01().rows[0], reference="图纸", sheet="温度")
        catalog = self.catalog([first, replace(first), replace(first, sheet=" ")])
        duplicate = catalog.duplicates[0]
        self.assertEqual(duplicate.positions, (1, 2, 3))
        self.assertEqual(duplicate.origins[0].positions, (1, 2))
        self.assertEqual(duplicate.unknown_origin_positions, (3,))
        self.assertEqual(catalog.group_counts[4], 1)
        self.assertEqual(catalog.quality, 4)

    def test_only_distinct_complete_unmarked_rules_create_ambiguity(self):
        first = replace(sig01().rows[0], task_id=None)
        partial = replace(first, condition="高温预警", reset=None)
        for rows, positions, expected in (
            ([partial], (1,), 0),
            ([first, partial], (2,), 0),
            ([first, partial, replace(partial, reset="自动复位")], (1, 2, 3), 1),
        ):
            with self.subTest(rows=rows):
                catalog = self.catalog(rows)
                self.assertEqual(catalog.group_counts, (1, 1, 0, 1, 0, 0, expected))
                self.assertEqual(catalog.problem_positions, positions)
                self.assertEqual(catalog.groups[0].owner_key, None)
                if expected:
                    self.assertEqual(catalog.ambiguous[0].positions, (1, 3))

    def test_quality_and_counts(self):
        rows = sig01().rows
        catalog = self.catalog(rows)
        self.assertEqual(catalog.row_counts, (7, 6, 1, 6, 1, 1, 0, 0, 5))
        self.assertEqual(catalog.group_counts, (2, 3, 3, 1, 1, 1, 0))
        self.assertEqual(catalog.problem_positions, (1, 2, 5, 6, 7))
        variants = (
            self.catalog([], ref=" "),
            self.catalog([]),
            self.catalog([replace(rows[0], task_id=" ")]),
            self.catalog(rows[:2]),
            self.catalog([replace(rows[0], number=True)]),
            self.catalog([replace(rows[0], task_id=None)]),
        )
        self.assertEqual(tuple(item.quality for item in variants), (1, 2, 3, 4, 4, 5))
        self.assertEqual(variants[0].problem_positions, ())
        self.assertEqual(variants[2].group_counts, (1, 1, 0, 0, 0, 0, 0))
        self.assertEqual(variants[4].row_counts, (1, 1, 0, 1, 0, 0, 0, 1, 1))
        for item in (catalog, *variants):
            row_counts = item.row_counts
            self.assertEqual(row_counts[0], row_counts[1] + row_counts[2])
            self.assertEqual(row_counts[0], row_counts[3] + row_counts[4])
