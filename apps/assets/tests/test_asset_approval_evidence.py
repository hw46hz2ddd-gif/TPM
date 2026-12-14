import importlib
import importlib.util
import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase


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
