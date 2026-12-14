import importlib
import importlib.util
import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from apps.assets.services.source_remediation import APPROVAL_HEADERS


EXPECTED_APPROVAL_HEADERS_V1 = (
    "批准_Asset ID",
    "批准_父资产 ID",
    "批准_设备名称",
    "批准_型号",
    "批准_制造商",
    "批准_序列号",
    "批准_投用日期",
    "批准_关键度",
    "批准_个人责任人",
    "批准_位置",
    "批准_描述",
    "批准_型号标记",
    "批准_生产线",
    "批准_工序",
    "审核备注",
)


class CommissioningValueTests(SimpleTestCase):
    def setUp(self):
        super().setUp()
        module_name = "apps.assets.services.asset_approval_evidence"
        self.assertIsNotNone(
            importlib.util.find_spec(module_name),
            "asset approval evidence service must exist",
        )
        module = importlib.import_module(module_name)
        self.normalize = module.normalize_commissioning_value

    def test_normalizes_blank_text_and_integer_values(self):
        cases = (
            (None, ""),
            ("   ", ""),
            (" 2020 ", "2020"),
            (2020, "2020"),
            (2020.0, "2020"),
        )

        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(self.normalize(value), expected)

    def test_normalizes_finite_decimals_without_exponent_or_trailing_zeros(self):
        cases = (
            (Decimal("2020.500"), "2020.5"),
            (Decimal("1E+3"), "1000"),
            (Decimal("1E-7"), "0.0000001"),
            (1.25, "1.25"),
        )

        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(self.normalize(value), expected)

    def test_normalizes_dates_and_datetimes_to_iso_8601(self):
        timestamp = datetime(
            2020,
            5,
            6,
            7,
            8,
            9,
            123456,
            tzinfo=timezone(timedelta(hours=8)),
        )

        self.assertEqual(self.normalize(date(2020, 5, 6)), "2020-05-06")
        self.assertEqual(
            self.normalize(timestamp),
            "2020-05-06T07:08:09.123456+08:00",
        )

    def test_rejects_boolean_nonfinite_and_unknown_values(self):
        for value in (True, False, math.nan, math.inf, -math.inf, object()):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    self.normalize(value)


class ApprovedValueSerializationTests(SimpleTestCase):
    def setUp(self):
        super().setUp()
        module = importlib.import_module(
            "apps.assets.services.asset_approval_evidence"
        )
        self.assertTrue(hasattr(module, "APPROVAL_SCHEMA_VERSION"))
        self.assertTrue(hasattr(module, "APPROVAL_HEADERS_V1"))
        self.assertTrue(hasattr(module, "serialize_approved_values"))
        self.assertTrue(hasattr(module, "validate_approved_values"))
        self.module = module

    def test_serializes_exact_version_one_headers_and_tagged_literals(self):
        timestamp = datetime(
            2020,
            5,
            6,
            7,
            8,
            9,
            123456,
            tzinfo=timezone(timedelta(hours=8)),
        )
        values = (
            None,
            "=MANUAL",
            7,
            Decimal("1.2300"),
            2.5,
            True,
            date(2020, 5, 6),
            timestamp,
            "Owner",
            "Location",
            "Description",
            "Model mark",
            "Line",
            "Process",
            "Review note",
        )

        payload = self.module.serialize_approved_values(values)

        self.assertEqual(self.module.APPROVAL_SCHEMA_VERSION, 1)
        self.assertEqual(self.module.APPROVAL_HEADERS_V1, EXPECTED_APPROVAL_HEADERS_V1)
        self.assertEqual(self.module.APPROVAL_HEADERS_V1, APPROVAL_HEADERS)
        self.assertEqual(payload["headers"], list(EXPECTED_APPROVAL_HEADERS_V1))
        self.assertEqual(
            payload["values"][:8],
            [
                {"type": "blank", "value": None},
                {"type": "string", "value": "=MANUAL"},
                {"type": "integer", "value": 7},
                {"type": "decimal", "value": "1.2300"},
                {"type": "decimal", "value": "2.5"},
                {"type": "boolean", "value": True},
                {"type": "date", "value": "2020-05-06"},
                {
                    "type": "datetime",
                    "value": "2020-05-06T07:08:09.123456+08:00",
                },
            ],
        )
        self.module.validate_approved_values(payload)

    def test_decimal_evidence_never_uses_exponent_notation(self):
        values = (Decimal("1E+3"),) + (None,) * 14

        payload = self.module.serialize_approved_values(values)

        self.assertEqual(
            payload["values"][0],
            {"type": "decimal", "value": "1000"},
        )

    def test_serialize_approved_values_rejects_ambiguous_and_unknown_types(self):
        boolean_payload = self.module.serialize_approved_values(
            (True,) + (None,) * 14
        )
        self.assertEqual(
            boolean_payload["values"][0],
            {"type": "boolean", "value": True},
        )

        for value in (math.nan, math.inf, -math.inf, object()):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    self.module.serialize_approved_values((value,) + (None,) * 14)

        with self.assertRaises(ValidationError):
            self.module.serialize_approved_values((None,) * 14)

        invalid_tag = self.module.serialize_approved_values((None,) * 15)
        invalid_tag["values"][0] = {"type": "unknown", "value": None}
        with self.assertRaises(ValidationError):
            self.module.validate_approved_values(invalid_tag)
