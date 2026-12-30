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


    def test_current_and_holiday_price_labels(self):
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

    def test_repeat_and_boundaries(self):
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
                if day >= date(2027, 2, 1):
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
            with patch.object(collections, "REVIEWED_PRICES", dict.fromkeys(collections.REVIEWED_PRICES, "changed")):
                self.assertNotIn("₽", collections.render_card(card, 1, "mezhsezon-5530", date(2026, 12, 30)))
