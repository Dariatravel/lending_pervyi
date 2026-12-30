from datetime import date
import sys
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_podborki_from_filters as collections

GRACE = "/kvartira/greys-kvartira-1564/"
VILLA = "villa-lyubov-vyhod-iz-otelya-srazu-na-plyazh-2716"
WHITE = "belyy-dom-domiki-i-apartamenty-4081"


class OffseasonCollectionOffersTest(unittest.TestCase):
    def test_exclusion_is_limited_to_two_pages(self):
        cards = {card.href: card for card in collections.load_cards()}
        assert GRACE in cards
        for slug in ("mezhsezon", "mezhsezon-5542"):
            assert not collections.offseason_members(slug, [GRACE], cards)
        assert collections.offseason_members("kvartiry-vse-varianty", [GRACE], cards)


    @patch.object(collections, "reviewed_prices", return_value=True)
    @patch.object(collections, "offseason_price_rows", return_value={
        VILLA: collections.OFFSEASON_DECEMBER_OFFERS[VILLA][0],
        WHITE: collections.OFFSEASON_DECEMBER_OFFERS[WHITE][0],
    })
    def test_current_and_holiday_price_labels(self, rows, reviewed):
        label = collections.offseason_offer_html
        assert "3 500 ₽" in label("mezhsezon", VILLA, date(2026, 12, 6))
        assert "до 7 дней" in label("mezhsezon-5530", VILLA, date(2026, 12, 6))
        assert "уточняется" in label("mezhsezon-5530", VILLA, date(2026, 12, 30))
        assert "3 000 ₽" in label("mezhsezon-5541", WHITE, date(2026, 12, 24))
        assert "4 000 ₽" in label("mezhsezon-5541", WHITE, date(2026, 12, 25))
        assert not label("ldzaa-vse-varianty", VILLA, date(2026, 12, 6))
        assert "4 000 ₽" in label("mezhsezon", WHITE, date(2027, 1, 1))


    def test_changed_source_does_not_show_old_price(self):
        with patch.object(collections, "offseason_price_rows", return_value={VILLA: {"3600₽ - номер Комфорт"}}):
            assert not collections.offseason_offer_html("mezhsezon", VILLA, date(2026, 12, 6))

    @patch.object(collections, "reviewed_prices", return_value=True)
    def test_repeat_and_boundaries(self, reviewed):
        from datetime import timedelta
        import re
        selection = collections.Selection("mezhsezon", "Зима", lambda _: True, False)
        badge = '<strong class="early-booking-label">Раннее бронирование 2027</strong>'
        old = '<p class="catalog-card__price">Цена от <strong>9 999 ₽</strong><br>' + badge + '</p>'
        for number, slug in collections.HOLIDAY_SLUGS.items():
            card = collections.Card(f"/hotels/{slug}/", slug, "", "", "", {}, old)
            for offset in range(39):
                day = date(2026, 12, 25) + timedelta(days=offset)
                expected = []
                if day >= date(2027, 2, 1) or (number in (2755, 4620) and day > date(2027, 1, 15)) or (number == 2716 and not date(2026, 12, 30) <= day <= date(2027, 1, 10)):
                    expected = ["9 999"]
                elif number == 4081:
                    expected = ["4 000"] if day.day <= 15 or day.month == 12 else ["3 000", "3 000", "5 000"]
                elif day <= date(2027, 1, 15):
                    if number in (4620, 5393):
                        expected = ["10 000"]
                    if number in (2755, 5316) and day >= date(2026, 12, 30):
                        expected = ["3 000", "8 400"] if number == 2755 else ["8 400"]
                with self.subTest(number=number, day=day):
                    page = collections.render_page(selection, [card], {}, "test", day)
                    self.assertEqual(page, collections.render_page(selection, [card], {}, "test", day))
                    self.assertEqual(re.findall(r"([0-9]+ [0-9]{3}) ₽", page), expected)
                    self.assertEqual(page.count(badge), 1)
                    if number in (2755, 5316) and day < date(2026, 12, 30):
                        self.assertIn("25–29 декабря", page)
            self.assertIn(old, collections.render_card(card, 1, "other", date(2026, 12, 30)))
            with patch.object(collections, "reviewed_prices", return_value=False):
                self.assertNotIn("₽", collections.render_card(card, 1, "mezhsezon-5530", date(2026, 12, 30)))
            with patch.object(collections, "offseason_price_rows", return_value={
                key: value[0] for key, value in collections.OFFSEASON_DECEMBER_OFFERS.items()
            }):
                self.assertIn(old, collections.render_card(card, 1, "mezhsezon", date(2026, 12, 24)))

    def test_changed_price_block_and_inactive_offer(self):
        import json
        import hashlib
        prices = [{"text": "Тестовый тариф"}]
        digest = hashlib.sha256(json.dumps(prices, sort_keys=True).encode()).hexdigest()
        for number in (2755, 5316):
            slug = collections.HOLIDAY_SLUGS[number]
            item = {"slug": slug, "prices": prices}
            if number == 5316:
                item = {"listings": [{"slug": slug, "details": {"prices": prices}}]}
            with patch.dict(collections.REVIEWED_PRICES, {number: digest}), patch.object(Path, "read_text") as read:
                read.return_value = json.dumps(item)
                self.assertTrue(collections.reviewed_prices(number))
                read.return_value = json.dumps(item, ensure_ascii=False).replace("Тестовый", "Новый")
                self.assertFalse(collections.reviewed_prices(number))
                if number == 5316:
                    item["listings"][0]["is_active"] = False
                    read.return_value = json.dumps(item)
                    self.assertFalse(collections.reviewed_prices(number))
                read.return_value = "null"
                self.assertFalse(collections.reviewed_prices(number))

    def test_parent_changed(self):
        for offer in (5316, 5393):
            with patch.object(collections, "reviewed_prices", side_effect=lambda n: n == offer):
                self.assertEqual(collections.holiday_label(offer, date(2026, 12, 30)), collections.UNKNOWN)

    def test_external_rates_take_priority(self):
        for slug in [*collections.LIVE_HOTELS, WHITE]:
            card = collections.Card(f"/hotels/{slug}/", slug, "", "", "", {}, "<strong>9 999 ₽</strong>")
            with patch.dict(collections.LIVE_HOTELS, {slug: "live"}), patch.object(
                collections, "offseason_offer_html", side_effect=AssertionError("static rate")
            ):
                for section in ("mezhsezon", "mezhsezon-5541", "novyy-god-2027"):
                    html = collections.render_card(card, 1, section, date(2026, 12, 30))
                    self.assertIn("Уточнить стоимость", html)
                    self.assertNotIn("₽", html)
