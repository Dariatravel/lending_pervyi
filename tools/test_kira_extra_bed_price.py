import sys
import unittest
from pathlib import Path

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from kira_public_export import render_prices


class ExtraBedTest(unittest.TestCase):
    def test_group_note_is_inside_same_header_as_its_title_in_both_modes(self):
        for mode in ("text", "rows"):
            group = dict(title="Номер", note="(цены указаны за трехместное размещение)", mode=mode,
                         rows=[dict(amount="3000", period="июнь", note="За ночь")], freeText="3000₽ - июнь")
            soup = BeautifulSoup(render_prices({"description": "БРОНИРОВАНИЕ 2027", "groups": [group]}), "html.parser")
            header = soup.select_one(".price-card__group-header")
            self.assertEqual(header.h3.text, "Номер")
            self.assertEqual(header.select_one(".price-card__group-note").text, group["note"])
            self.assertEqual([tag.name for tag in header.find_all(recursive=False)], ["h3", "p"])
            self.assertEqual(soup.select_one("li").text, "3000₽ - июнь · За ночь")
            self.assertEqual(header.find_next_sibling().get("class"), ["price-card__seasons"])

    def test_empty_note_does_not_create_empty_paragraph_or_empty_header(self):
        group = dict(title="Домик", note="  ", mode="rows", rows=[], freeText="")
        soup = BeautifulSoup(render_prices({"description": "", "groups": [group]}), "html.parser")
        self.assertEqual(soup.select_one(".price-card__group-header").get_text(), "Домик")
        self.assertIsNone(soup.select_one(".price-card__group-note"))
        group["title"] = ""
        soup = BeautifulSoup(render_prices({"description": "", "groups": [group]}), "html.parser")
        self.assertIsNone(soup.select_one(".price-card__group-header"))

    def test_note_without_title_is_preserved_and_html_is_escaped(self):
        note = "За троих\n<script>alert(1)</script>"
        group = dict(title="", note=note, mode="rows", rows=[], freeText="")
        soup = BeautifulSoup(render_prices({"description": "", "groups": [group]}), "html.parser")
        header = soup.select_one(".price-card__group-header")
        self.assertEqual(header.p.text, note)
        self.assertIsNone(header.h3)
        self.assertIsNone(soup.find("script"))

    def test_extra_has_own_style_in_both_modes_and_keeps_note(self):
        group = dict(title="Номера", note="За троих", mode="rows",
                     rows=[dict(amount="4000", period="июнь", note=""),
                           dict(amount="500", period="четвёртое допместо", note="за ночь", extra=True)],
                     freeText="4000₽ - июнь\n500₽ - четвёртое допместо")
        for mode in ("text", "rows"):
            doc = {"description":"Бронирование 2027","groups":[{**group, "mode":mode}]}
            soup = BeautifulSoup(render_prices(doc), "html.parser")
            self.assertEqual(soup.select_one("li.price-card__extra").text, "500₽ - четвёртое допместо · за ночь")
            self.assertEqual(soup.select_one("li:not(.price-card__extra)").text, "4000₽ - июнь")
