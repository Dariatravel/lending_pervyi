import sys
import unittest
import json
from tempfile import TemporaryDirectory
from unittest.mock import patch
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from sync_catalog_from_telegram import render_detail_page
import kira_public_export as export


class GuestPageTest(unittest.TestCase):
    def page(self, slug):
        parsed = {"title": "Тест", "sections": [
            {"label": "Коротко об объекте", "lines": ["Короткий текст"]},
            {"label": "Рядом", "lines": ["Парк"]},
            {"label": "Отель", "lines": ["Описание"]},
        ], "prices": ["4000₽ - июнь"]}
        media = [{"kind": "photo", "source_url": "https://example.org/one.jpg",
                  "category_title": "Домик", "category_badge": "<вид>"},
                 {"kind": "photo", "source_url": "https://example.org/two.jpg"}]
        conditions = dict.fromkeys(export.PUBLIC_CONDITIONS)
        conditions["Заезд с"] = "14"
        sample = dict(hotel_id=export.HOTEL, slug=export.SLUG, guest_title=None, guest_address=None,
                      guest_description=None, guest_nearby=None, media=[], groups=[], conditions=conditions, prices=None)
        with TemporaryDirectory() as folder:
            snapshot = Path(folder, "sample.json")
            snapshot.write_text(json.dumps(sample))
            with patch.object(export, "SNAPSHOT", snapshot):
                return BeautifulSoup(render_detail_page("hotel", slug, "", "", parsed, media,
                                                     "/hotels/" + slug + "/"), "html.parser")

    def test_working_template_order_and_public_fields(self):
        soup = self.page("kira-gostevoy-kompleks-2725")
        main = soup.select_one(".hotel-site-concept__detail-main")
        self.assertEqual([el.text.strip() for el in main.select("h2")],
                         ["Об объекте", "Фото и видео", "Отель", "✔️ Рядом", "✔️ВАЖНО:"])
        self.assertEqual(main.select_one(".media-group-badge").text, "<вид>")
        self.assertEqual(len(main.select(".media-group-card")), 2)
        self.assertEqual(len(main.select(".media-grid img")), 2)
        self.assertTrue(soup.select_one("#prices + .guest-conditions"))
        self.assertIn("14:00", soup.select_one(".guest-conditions").text)
        self.assertIn("4000", soup.select_one("#prices").text)

    def test_other_objects_keep_original_layout(self):
        soup = self.page("drugoy-obekt")
        self.assertIsNone(soup.select_one(".guest-conditions, .media-group-frame"))
        self.assertEqual(len(soup.select(".media-grid img")), 2)

    def test_samshit_snapshot_survives_telegram_render(self):
        slug = export.SAMSHIT_SLUG
        conditions = dict.fromkeys((*export.PUBLIC_CONDITIONS, "Уборка"))
        conditions["Заезд с"] = "14"
        sample = dict(
            hotel_id=export.SAMSHIT_HOTEL, slug=slug, guest_title="Самшит — демо CRM",
            guest_address="Пицунда, ул. Гицба, 1", guest_description="✔️ ДОМИКИ:\nОписание из кабинета.",
            guest_nearby="Две минуты до пляжа.", guest_summary=None,
            guest_highlights="Небольшая зелёная территория.",
            media=[{"id": "00000000-0000-4000-8000-000000000001",
                    "key": f"media/hotels/{slug}/photo-01.jpg", "kind": "photo", "group": "Домик"}],
            groups=[{"title": "Домик", "badge": "Из CRM"}], conditions=conditions,
            prices={"description": "Сезон 2027 · демо", "groups": [{"title": "Домик", "note": "",
                "mode": "rows", "freeText": "", "rows": [{"amount": "4500", "period": "июнь", "note": ""}]}]},
        )
        parsed = {"title": "Самшит · Telegram", "sections": [
            {"label": "Домики", "lines": ["Описание из Telegram."]},
        ], "prices": ["9900₽ - июнь"]}
        media = [{"kind": "photo", "source_url": "https://example.org/one.jpg"}]
        with TemporaryDirectory() as folder, patch.object(export, "SNAPSHOT", Path(folder, export.SLUG + ".json")):
            def render():
                return render_detail_page("hotel", slug, "", "", parsed, media, "/hotels/" + slug + "/")
            self.assertIn("Описание из Telegram.", render())
            export.snapshot_path(slug).write_text(json.dumps(sample))
            page = render()
            self.assertNotIn("Описание из Telegram.", page)
            self.assertNotIn("9900", page)
            self.assertIn("Описание из кабинета.", page)
            self.assertIn("4500", page)
            self.assertIn("14:00", page)
            gallery = BeautifulSoup(page, "html.parser").select_one(".hotel-media-section")
            self.assertIn("Из CRM", gallery.get_text())
            self.assertEqual([image["src"].split("/")[-1] for image in gallery.select("img")], ["photo-01.jpg"])
            self.assertEqual(export.apply_snapshot(page, sample, slug), page)
            partial = dict(sample, guest_title=None, guest_address=None, prices=None, media=[], groups=[])
            restored = export.keep_last_published_fields(partial, sample)
            self.assertEqual(restored, sample)
            self.assertEqual(export.apply_snapshot(page, restored, slug), page)
            export.snapshot_path(slug).write_text(json.dumps(restored))
            self.assertEqual(render(), page)
            other = render_detail_page("hotel", "other-hotel", "", "", parsed, media, "/hotels/other-hotel/")
            self.assertIn("Описание из Telegram.", other)

            current = (ROOT / "hotels" / slug / "index.html").read_text(encoding="utf-8")
            preview = export.apply_snapshot(current, sample, slug)
            self.assertIn("Самшит — демо CRM", preview)
            self.assertIn("Описание из кабинета.", preview)
            self.assertIn("14:00", preview)
            self.assertIn("Отзывы гостей", preview)
            self.assertEqual(export.apply_snapshot(preview, sample, slug), preview)
