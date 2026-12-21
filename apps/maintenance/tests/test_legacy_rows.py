from dataclasses import FrozenInstanceError, replace
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from apps.maintenance.legacy_rows import LegacyPlanRow, prepare_rows


ROW = LegacyPlanRow(
    source_ref=" A.xlsx ", sheet=" 计划 ", row_number=2, asset_code=" A ",
    task_id=" STRASSE ", description_cn=" 紧固 ", responsible=" Maintenance ",
    cadence=" WEEKLY ", period_text=" 每季度 ",
)


class LegacyRowTests(SimpleTestCase):
    def test_call_error(self):
        for catalog, rows in ((None, (ROW,)), ("id", (ROW,)), (uuid4(), []), (uuid4(), ())):
            with self.assertRaises(ValidationError) as ctx:
                prepare_rows(catalog, rows)
            self.assertEqual(ctx.exception.code, "invalid_preflight")
            self.assertFalse(ctx.exception.params)
        with self.assertRaises(ValidationError) as ctx:
            prepare_rows(uuid4(), (ROW, None))
        exc = ctx.exception
        self.assertEqual((exc.code, exc.params["position"]), ("invalid_preflight", 2))

    def test_position(self):
        first, second = prepare_rows(uuid4(), (ROW, replace(ROW, task_id="001", row_number=3)))
        self.assertEqual((first.position, first.asset_key, first.task_key), (1, "a", "strasse"))
        self.assertEqual((first.description, first.responsible, first.cadence), ("紧固", "maintenance", "weekly"))
        self.assertEqual((first.location, second.task_key), (("A.xlsx", "计划", 2), "001"))

    def test_bad_coordinate(self):
        bad, = prepare_rows(uuid4(), (replace(
            ROW, row_number=True, asset_code=1, task_id="a\x00", description_cn=" ", cadence="Yearly",
        ),))
        self.assertEqual((bad.location, bad.issues[0].path), (None, "row_number"))
        self.assertEqual({i.path for i in bad.issues},
                         {"asset_code", "task_id", "row_number", "description_cn", "cadence"})
        self.assertIsNone(bad.task_key)
        self.assertEqual(bad.raw.asset_code, 1)

    def test_original(self):
        data = {"frequency": "quarterly"}
        row, = prepare_rows(uuid4(), (replace(ROW, parameters=data),))
        data.clear()
        self.assertEqual((row.raw.period_text, dict(row.values)["frequency"]), (" 每季度 ", "quarterly"))
        self.assertEqual(row.raw.source_ref, " A.xlsx ")
        self.assertEqual(row.raw.parameters, row.values)
        with self.assertRaises(FrozenInstanceError):
            row.raw.sheet = ""

    def test_repeated_location(self):
        for row in prepare_rows(uuid4(), (ROW, replace(ROW, sheet="计划"))):
            self.assertEqual([(i.code, i.related) for i in row.issues], [("source_duplicate", (1, 2))])

    def test_unknown_objects_never_escape(self):
        class Trap:
            def fail(self, *args):
                raise AssertionError("unexpected evaluation")

            __str__ = __repr__ = __bool__ = __eq__ = fail

        row, = prepare_rows(uuid4(), (replace(
            ROW, asset_id=Trap(), reference=Trap(), parameters={"basis": Trap(), "value": []},
        ),))
        self.assertIsNone(row.raw.asset_id)
        self.assertIsNone(row.raw.reference)
        self.assertEqual(row.values, ())
        self.assertEqual({i.path for i in row.issues},
                         {"asset_id", "reference", "parameters.basis", "parameters.value"})
