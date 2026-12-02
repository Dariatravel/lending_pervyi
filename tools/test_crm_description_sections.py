"""Описание из CRM: блоки, повторная выгрузка и сохранность остальных разделов."""
import copy
import json
import sys
import unittest
from pathlib import Path
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import kira_public_export as export


class DescriptionSectionsTest(unittest.TestCase):
    def setUp(self):
        self.page = export.PAGE.read_text()
        self.data = json.loads(export.SNAPSHOT.read_text())

    def apply(self, description, **overrides):
        data = dict(copy.deepcopy(self.data), guest_description=description, **overrides)
        return export.apply_snapshot(self.page, data), data

    def titles(self, page):
        soup = BeautifulSoup(page, "html.parser")
        return [s.h2.get_text().removeprefix("✔️ ") for s in soup.select("section[data-crm-description]")]

    def test_each_block_has_one_checkmark_after_repeated_export(self):
        page, data = self.apply("✔️НОМЕРА:\nКровать.\n✅ **Домики:**\nДва домика.\nТЕРРИТОРИЯ:\nСад.")
        expected = ["✔️ НОМЕРА", "✔️ Домики", "✔️ ТЕРРИТОРИЯ"]
        for _ in range(3):
            soup = BeautifulSoup(page, "html.parser")
            self.assertEqual([h.get_text() for h in soup.select("[data-crm-description] h2")], expected)
            page = export.apply_snapshot(page, data)

    def test_kira_sections_and_dedicated_nearby(self):
        page, data = self.apply(self.data["guest_description"])
        self.assertEqual(self.titles(page), ["НОМЕРА", "ДОМИКИ", "ТЕРРИТОРИЯ"])
        soup = BeautifulSoup(page, "html.parser")
        self.assertEqual(len([h for h in soup.select("h2") if h.text.strip("✔️: ").casefold() == "рядом"]), 1)
        self.assertEqual(export.apply_snapshot(page, data), page)
        self.assertEqual(len(soup.select(".media-group-frame [data-crm-media-id]")), len(data["media"]))

    def test_plain_text_and_intro_do_not_disappear(self):
        plain = "Тихий двор.\nВ номере **балкон**."
        page, _ = self.apply(plain)
        self.assertEqual(self.titles(page), ["Об объекте"])
        block = BeautifulSoup(page, "html.parser").select_one("[data-crm-description]")
        self.assertEqual([p.get_text() for p in block.select("p")], ["Тихий двор.", "В номере балкон."])
        self.assertEqual(block.strong.text, "балкон")
        page, _ = self.apply("Короткое вступление.\nНОМЕРА:\nДвуспальная кровать.")
        self.assertEqual(self.titles(page), ["Об объекте", "НОМЕРА"])

    def test_heading_formats_and_line_endings(self):
        for heading in ["✔️НОМЕРА:", "✅ Номера:", "✔️**НОМЕРА:**", "✅ **Номера:**", "**✔️НОМЕРА:**", "**Номера:**", "**Номера**:", "## Номера", "Номера"]:
            with self.subTest(heading=heading):
                sections = export.description_sections(heading + "\r\nКровать.\r\n\r\nТЕРРИТОРИЯ:\r\nСад.")
                self.assertEqual([title.casefold() for title, _ in sections], ["номера", "территория"])
                self.assertEqual([lines for _, lines in sections], [["Кровать."], ["Сад."]])

    def test_custom_headings_and_colons_in_prose(self):
        self.assertEqual(export.description_sections("Для велосипедистов:\nНавес."), [("Для велосипедистов", ["Навес."])])
        text = "В номере: кровать и шкаф.\nЗаезд в 14:00\nhttps://example.com"
        self.assertEqual(export.description_sections(text), [("Об объекте", text.splitlines())])

    def test_edited_and_cleared_description_replaces_old_blocks(self):
        page, data = self.apply("НОМЕРА:\nСтарое.\nДОМИКИ:\nУдаляемый домик.")
        data["guest_description"] = "ТЕРРИТОРИЯ:\nНовый сад."
        updated = export.apply_snapshot(page, data)
        self.assertEqual(self.titles(updated), ["ТЕРРИТОРИЯ"])
        self.assertNotIn("Удаляемый домик.", updated)
        self.assertNotIn("Старое.", updated)
        data["guest_description"] = ""
        cleared = export.apply_snapshot(updated, data)
        self.assertEqual(self.titles(cleared), [])
        self.assertIsNotNone(BeautifulSoup(cleared, "html.parser").select_one("[data-static-important]"))
        self.assertEqual(export.apply_snapshot(cleared, data), cleared)

    def test_nearby_inside_description_without_separate_field(self):
        page, data = self.apply("НОМЕРА:\nКровать.\nРЯДОМ:\nЛес.", guest_nearby="")
        self.assertEqual(self.titles(page), ["НОМЕРА", "РЯДОМ"])
        self.assertIn("Лес.", page)
        self.assertEqual(export.apply_snapshot(page, data), page)
        data["guest_nearby"] = "Рынок."
        changed = export.apply_snapshot(page, data)
        self.assertEqual(self.titles(changed), ["НОМЕРА"])
        self.assertNotIn("Лес.", changed)
        self.assertIn("Рынок.", changed)
        self.assertEqual(export.apply_snapshot(changed, data), changed)

    def test_no_summary_and_safe_markup_preserve_prices_conditions_media(self):
        baseline = BeautifulSoup(export.apply_snapshot(self.page, self.data), "html.parser")
        page, data = self.apply("НОМЕРА:\n**Балкон** <script>alert(1)</script>\n## Для гостей\n[Карта](https://example.com)", guest_summary="")
        soup = BeautifulSoup(page, "html.parser")
        self.assertIsNone(soup.select_one("[data-crm-summary]"))
        self.assertEqual(self.titles(page), ["НОМЕРА", "Для гостей"])
        description = soup.select_one("[data-crm-description]")
        self.assertIsNone(description.find("script"))
        self.assertEqual(description.strong.text, "Балкон")
        self.assertIn("&lt;script&gt;", page)
        self.assertEqual(str(soup.select_one("#prices")), str(baseline.select_one("#prices")))
        self.assertEqual(str(soup.select_one(".guest-conditions")), str(baseline.select_one(".guest-conditions")))
        self.assertEqual(str(soup.select_one(".media-group-frame")), str(baseline.select_one(".media-group-frame")))
        self.assertEqual(export.apply_snapshot(page, data), page)

    def test_null_summary_from_crm_clears_previous_optional_caption(self):
        page, data = self.apply("НОМЕРА:\nКровать.", guest_summary=None)
        soup = BeautifulSoup(page, "html.parser")
        self.assertIsNone(soup.select_one("[data-crm-summary]"))
        self.assertEqual(self.titles(page), ["НОМЕРА"])
        self.assertEqual(export.apply_snapshot(page, data), page)

    def test_null_description_keeps_existing_content(self):
        page, data = self.apply("НОМЕРА:\nКровать.")
        data["guest_description"] = None
        self.assertEqual(self.titles(export.apply_snapshot(page, data)), ["НОМЕРА"])


if __name__ == "__main__":
    unittest.main()
