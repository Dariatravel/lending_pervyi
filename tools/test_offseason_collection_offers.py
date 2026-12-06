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
        assert "5 000 ₽" in label("mezhsezon-5530", VILLA, date(2026, 12, 30))
        assert "3 000 ₽" in label("mezhsezon-5541", WHITE, date(2026, 12, 24))
        assert "4 000 ₽" in label("mezhsezon-5541", WHITE, date(2026, 12, 25))
        assert not label("ldzaa-vse-varianty", VILLA, date(2026, 12, 6))
        assert not label("mezhsezon", WHITE, date(2027, 1, 1))


    def test_changed_source_does_not_show_old_price(self):
        with patch.object(collections, "offseason_price_rows", return_value={VILLA: {"3600₽ - номер Комфорт"}}):
            assert not collections.offseason_offer_html("mezhsezon", VILLA, date(2026, 12, 6))
