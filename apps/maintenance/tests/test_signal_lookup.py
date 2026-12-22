from dataclasses import replace
from importlib import import_module
from importlib.util import find_spec

from django.test import SimpleTestCase

from ..signal_catalog import build_catalog
from ..signal_input import SignalList, prepare_signals
from .signal_fixtures import sig01


def positions(rows):
    return tuple(row.position for row in rows)


class SignalLookupTests(SimpleTestCase):
    def catalog(self, *rows):
        return build_catalog(prepare_signals(SignalList("SIG-LOOKUP", "1", "合成资料", rows)))

    def lookup(self, catalog, owner_key="m02"):
        module_name = "apps.maintenance.signal_lookup"
        self.assertIsNotNone(find_spec(module_name), "signal lookup module is missing")
        module = import_module(module_name)
        self.assertTrue(hasattr(module, "lookup_signals"))
        return module.lookup_signals(catalog, key=("a", "T1", "轴承温度"), owner_key=owner_key)

    def test_same_row_joint_key(self):
        base = sig01().rows[0]
        different_source = replace(base, source=" T2 ")
        different_name = replace(base, signal=" 温度 ")
        different_asset = replace(base, asset_code="B")
        hints = (different_source, different_name, different_asset)

        first = self.lookup(self.catalog(*hints))
        self.assertEqual(positions(first.exact), ())
        self.assertEqual(positions(first.near_source), (1,))
        self.assertEqual(positions(first.near_name), (2,))
        self.assertEqual(positions(first.possible), ())
        self.assertEqual(dict(first.near_source[0].raw)["source"], " T2 ")
        self.assertEqual(dict(first.near_name[0].raw)["signal"], " 温度 ")

        full = self.lookup(self.catalog(
            *hints, base, replace(base, task_id="O01"), replace(base, task_id=None),
            replace(base, task_id=" "), replace(base, number=19),
            replace(base, source=None),
        ))
        self.assertEqual(positions(full.exact), (4, 5, 6, 7, 8))
        self.assertEqual(positions(full.direct), (4, 8))
        self.assertEqual(positions(full.other), (5,))
        self.assertEqual(positions(full.untagged), (6,))
        self.assertEqual(positions(full.invalid), (7,))
        self.assertEqual(positions(full.near_source), (1,))
        self.assertEqual(positions(full.near_name), (2,))
        self.assertEqual(positions(full.possible), (7, 9))
        self.assertEqual(tuple(row.number for row in full.direct), (18, 19))
        self.assertEqual(tuple(dict(row.raw)["task_id"] for row in full.exact),
                         ("M02", "O01", None, " ", "M02"))

        foreign = self.lookup(self.catalog(different_asset, replace(different_asset, source=None)))
        for member in ("exact", "direct", "other", "untagged", "invalid", "near_source",
                       "near_name", "possible"):
            with self.subTest(member=member):
                self.assertEqual(getattr(foreign, member), ())

    def test_exclude_known_mismatch(self):
        base = sig01().rows[0]
        uncertain = replace(base, source=None, reset=" 自动复位 ", number=25)
        variants = (
            ("source missing", uncertain, (2,), (1,), (), 0),
            ("same source", replace(uncertain, source="T1"), (), (1, 2), (), 1),
            ("different source", replace(uncertain, source="T2"), (), (1,), (2,), 0),
            ("different asset", replace(uncertain, asset_code="B"), (), (1,), (), 0),
        )
        for label, row, possible, direct, hints, conflicts in variants:
            with self.subTest(label=label):
                catalog = self.catalog(base, row)
                matches = self.lookup(catalog)
                self.assertEqual(positions(matches.possible), possible)
                self.assertEqual(positions(matches.direct), direct)
                self.assertEqual(positions(matches.near_source), hints)
                self.assertEqual(catalog.group_counts[5], conflicts)
                self.assertEqual(dict(catalog.prepared.rows[1].raw)["reset"], " 自动复位 ")
                self.assertEqual(catalog.prepared.rows[1].number, 25)

    def test_partial_location_or_bad_task(self):
        base = sig01().rows[0]
        for fields in (("signal",), ("source",), ("asset_code",), ("asset_code", "source", "signal")):
            with self.subTest(fields=fields):
                catalog = self.catalog(replace(base, **dict.fromkeys(fields)))
                matches = self.lookup(catalog)
                self.assertEqual(positions(matches.possible), (1,))
                self.assertEqual(matches.exact, ())
                self.assertEqual(matches.near_source, ())
                self.assertEqual(matches.near_name, ())
                self.assertEqual(catalog.row_counts[:3], (1, 0, 1))
                self.assertEqual(catalog.group_counts[1:], (0, 0, 0, 0, 0, 0))
                for field in fields:
                    self.assertIsNone(dict(matches.possible[0].raw)[field])

        for label, row in (
            ("source", replace(base, signal=None, source="T2")),
            ("name", replace(base, source=None, signal="油压")),
        ):
            with self.subTest(mismatched_field=label):
                self.assertEqual(self.lookup(self.catalog(row)).possible, ())

        catalog = self.catalog(replace(base, task_id="  "))
        matches = self.lookup(catalog)
        self.assertEqual(positions(matches.exact), (1,))
        self.assertEqual(matches.exact, matches.invalid)
        self.assertEqual(matches.exact, matches.possible)
        self.assertEqual(matches.untagged, ())
        self.assertEqual(dict(matches.invalid[0].raw)["task_id"], "  ")
        self.assertEqual(catalog.row_counts, (1, 1, 0, 1, 0, 0, 1, 0, 1))
        self.assertEqual(catalog.group_counts, (1, 1, 0, 0, 0, 0, 0))

    def test_blind_row_with_owner(self):
        base = sig01().rows[0]
        blind = replace(base, asset_code=" ", source="\x00", signal=None, task_id=" O01 ")
        for task_id, affected in ((" O01 ", ("O01",)), (None, ("M02", "O01"))):
            with self.subTest(task_id=task_id):
                catalog = self.catalog(replace(blind, task_id=task_id))
                actual_affected = []
                for owner in ("M02", "O01"):
                    matches = self.lookup(catalog, owner.lower())
                    self.assertEqual(matches.exact, ())
                    self.assertEqual(matches.near_source, ())
                    self.assertEqual(matches.near_name, ())
                    if matches.possible:
                        actual_affected.append(owner)
                        self.assertEqual(positions(matches.possible), (1,))
                        raw = dict(matches.possible[0].raw)
                        self.assertEqual((raw["asset_code"], raw["source"], raw["signal"], raw["task_id"]),
                                         (" ", "\x00", None, task_id))
                self.assertEqual(tuple(actual_affected), affected)
                self.assertEqual(catalog.group_counts, (0, 0, 0, 0, 0, 0, 0))
