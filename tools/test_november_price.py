from datetime import date, datetime
from unittest.mock import patch
import json
import unittest
from pathlib import Path

from build_min_prices import monthly_min_prices


NOVEMBER_FIXTURE = Path(__file__).with_name("fixtures") / "november_catalog_prices_2026.json"


class NovemberPriceTests(unittest.TestCase):
    def test_prices_in_catalog_on_review_date(self):
        prices_by_slug = json.loads(NOVEMBER_FIXTURE.read_text(encoding="utf-8"))
        expected = {
            "zhasmin-mini-otel-3736": 1700,
            "morskaya-laguna-gostinitsa-s-zavtrakami-3418": None,
            "flamingo-gostevoy-dom-5018": None,
            "boho-kompleks-polnogo-schastya-u-morya-4783": None,
        }
        for slug, value in expected.items():
            with self.subTest(slug=slug):
                prices = prices_by_slug[slug]
                self.assertEqual(monthly_min_prices(prices, date(2026, 11, 25)).get(11), value)

    def test_review_year_is_independent_of_system_clock(self):
        rows = json.loads(NOVEMBER_FIXTURE.read_text(encoding="utf-8"))[
            "morskaya-laguna-gostinitsa-s-zavtrakami-3418"
        ]
        for year in (2025, 2026, 2027):
            with self.subTest(year=year), patch("build_min_prices.datetime") as clock:
                clock.now.return_value = datetime(year, 1, 1)
                self.assertNotIn(11, monthly_min_prices(rows, date(2026, 11, 25)))
                offer = [{"kind": "price", "text": "3500 ₽ с 1 по 10 ноября"}]
                self.assertEqual(monthly_min_prices(offer, date(2026, 11, 10))[11], 3500)
                self.assertNotIn(11, monthly_min_prices(offer, date(2026, 11, 11)))
