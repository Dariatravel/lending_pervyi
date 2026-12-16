import unittest
import json
from pathlib import Path
from unittest.mock import patch
from datetime import date

if __package__:
    from .resort_prices import price_for
else:
    from resort_prices import price_for


def test_public_layout_change():
    slug = "mulberri-otel-na-plyazhe-s-basseynom-i-kafe-3074"
    layout = json.loads((Path(__file__).resolve().parents[1]/"data"/"hotel-public-layout"/(slug+".json")).read_text())
    layout["prices"]["groups"] = [
        dict(title="ЦЕНЫ 2027:",note="(стоимость указана за номер: люкс до 5 человек, комфорт до 4 человек без доп мест)"),
        dict(title="КОМФОРТ",mode="text",freeText="7000₽ - июнь (до 15 числа)\n10000₽ - с 15 июня / июль / август / сентябрь")]
    layout["conditions"]["Минимум ночей"]=3
    def amount(end, adults=4):
        with patch.object(Path,"read_text",return_value=json.dumps(layout)):
            return price_for(dict(slug=slug),"2027-06-14",end,adults,today=date(2026,12,16))["amount"]
    assert amount("2027-06-16") is None
    assert amount("2027-06-17")==27000
    assert amount("2027-06-17",5) is None
    layout["prices"]["groups"][1]["freeText"]="9000₽ - июнь"
    assert amount("2027-06-18")==36000


def quote(lines, start=None, end=None, **kw):
    listing = {"details": {"prices": [{"text": t} for t in lines.split("|")]}}
    return price_for(listing, start, end, today=date(2026, 12, 16), **kw)


BASE = "(БРОНИРОВАНИЕ 2027)|Двухместный номер|5000₽ - июнь|6000₽ - июль, август"


class Prices(unittest.TestCase):
    def test_change(self):
        for price, total in [(6000, 17000), (7000, 19000)]:
            p = quote(BASE.replace("6000", str(price)), "2027-06-30", "2027-07-03")
            self.assertEqual(p["amount"], total)
            self.assertEqual(p["availability"], "Наличие уточняется")

    def test_new_year(self):
        lines = "(2026)|Двухместный номер|3000₽ - декабрь|" + BASE.replace("июнь", "январь")
        self.assertEqual(quote(lines, "2026-12-31", "2027-01-02")["amount"], 8000)

    def test_same_room(self):
        lines = BASE + "|Четырёхместный номер|8000₽ - июль, сентябрь"
        self.assertEqual(quote(lines, month="2027-07", adults=4)["amount"], 8000)
        self.assertIsNone(quote(lines, "2027-08-31", "2027-09-02")["amount"])
        self.assertIsNone(quote(BASE, adults=4)["amount"])

    def test_age(self):
        lines = BASE + "|Дети до 4 лет без предоставления места бесплатно."
        mixed = lines + "|Четырёхместный номер|8000₽ - июль"
        self.assertIsNone(quote(mixed, adults=4, child_ages=[3])["amount"])
        self.assertEqual(quote(lines, child_ages=[3])["amount"], 5000)
        for ages in ([4], [None], [3, 3], [-1]):
            self.assertIsNone(quote(lines, child_ages=ages)["amount"])

    def test_minimum(self):
        lines = BASE + "|Брони от 7 дней"
        self.assertIsNone(quote(lines, "2027-08-26", "2027-09-01")["amount"])
        self.assertEqual(quote(lines, "2027-08-25", "2027-09-01")["amount"], 42000)
        self.assertIsNone(quote(lines, "2027-08-25", "2027-09-02")["amount"])

    def test_ambiguous(self):
        for lines in (BASE.split("|", 1)[1], BASE.replace("2027", "2025"),
                      BASE + "|обязательный сбор 500₽", BASE + "|скидка 10%",
                      BASE + "|9000₽ - июнь", BASE.replace("5000₽", "0₽"),
                      BASE.replace("5000₽", "5000₽ за человека")):
            p = quote(lines, month="2027-06")
            self.assertEqual(p["text"], "Стоимость уточняется", lines)
            self.assertIsNone(p["amount"])

    def test_house(self):
        lines = "(РАННЕЕ БРОНИРОВАНИЕ 2027)|(за домик, размещение до 4 человек)|7000₽ - июль, август"
        p = quote(lines, adults=4)
        self.assertEqual(p["amount"], 7000)
        self.assertIn("за дом", p["text"])
        self.assertIn("июль 2027", p["text"])

    def test_boundary(self):
        lines = BASE.replace("июнь", "июнь до 15").replace("июль", "июнь с 15, июль")
        self.assertIsNone(quote(lines, "2027-06-14", "2027-06-16")["amount"])
        self.assertEqual(quote(lines, "2027-06-14", "2027-06-15")["amount"], 5000)


if __name__ == "__main__":
    unittest.main()
