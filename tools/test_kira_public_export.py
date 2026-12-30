import copy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import kira_public_export as k


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.page = k.PAGE.read_text()
        self.soup = BeautifulSoup(self.page, "html.parser")
        # В этом сценарии проверяется первая привязка старой страницы по адресу.
        for item in self.soup.select("[data-crm-media-id]"):
            del item["data-crm-media-id"]
        for i, image in enumerate(self.soup.select(".media-group-card img")[:2], 1):
            image.attrs.pop("data-crm-original-key", None)
            image["src"] = f"https://storage.yandexcloud.net/abhazbereg-media/media/hotels/{k.SLUG}/photo-{i:02}.jpg"
        self.page = str(self.soup)
        keys = [k.media_key(item) for item in self.soup.select(".media-group-card img")][:2]
        self.rows = [dict(id="ab000000-0000-4000-8000-00000000000" + str(i),
                          key=key, kind="photo", group=name)
                     for i, (key, name) in enumerate(zip(keys, ["Домик", "Территория"]))]
        self.data = dict(hotel_id=k.HOTEL, slug=k.SLUG, guest_title=None, guest_address=None, guest_description=None, guest_nearby=None, guest_highlights=None, guest_summary=None, media=self.rows[::-1], prices=None,
                         conditions={field: None for field in (*k.PUBLIC_CONDITIONS, "Уборка")},
                         groups=[dict(title="Территория", badge="<Обзор>"), dict(title="Домик", badge="")])

    def test_gallery_uses_only_card_files_and_clears_prices(self):
        result = k.apply_snapshot(self.page, self.data)
        soup = BeautifulSoup(result, "html.parser")
        self.assertFalse(soup.select("#prices li"))
        self.assertEqual(len(soup.select(".media-group-card img")), 2)
        self.assertEqual([i.text for i in soup.select(".media-group-card h3")], ["Территория", "Домик"])
        self.assertEqual(soup.select_one(".media-group-card img")["data-crm-media-id"], self.rows[1]["id"])
        self.assertIn("&lt;Обзор&gt;", result)
        self.assertEqual(k.apply_snapshot(result, self.data), result)
        self.assertTrue(soup.select_one(".guest-conditions").has_attr("hidden"))

    def test_telegram_sections_are_removed_without_losing_crm_media(self):
        for section_id in ("supplemental-comments", "room-overviews"):
            with self.subTest(section_id=section_id):
                soup = BeautifulSoup(self.page, "html.parser")
                section = soup.new_tag("section", id=section_id)
                section.string = "Старые материалы Telegram"
                soup.select_one(".hotel-media-section").insert_after(section)
                result = k.apply_snapshot(str(soup), self.data)
                published = BeautifulSoup(result, "html.parser")
                self.assertIsNone(published.find(id=section_id))
                self.assertCountEqual(
                    [item["data-crm-media-id"] for item in published.select("[data-crm-media-id]")],
                    [item["id"] for item in self.rows],
                )
                self.assertEqual(k.apply_snapshot(result, self.data), result)

    def test_title_and_address_do_not_replace_description_beach_or_capacity(self):
        decorated = {**self.data, "guest_title":"Новое имя <дом>", "guest_address":"Гагра, тестовый адрес"}
        for has_address in (True, False):
            with self.subTest(has_address=has_address):
                original = BeautifulSoup(self.page, "html.parser")
                location = original.select_one("p.location")
                location.clear()
                expected = ["🏖️ Контрольный пляж", "👥 Контрольная вместимость"]
                for line in (["📍 Прежний адрес"] if has_address else []) + expected:
                    if location.contents:
                        location.append(original.new_tag("br"))
                    location.append(line)
                soup = BeautifulSoup(k.apply_snapshot(str(original), decorated), "html.parser")
                self.assertEqual(soup.h1.get_text(), decorated["guest_title"])
                lines = soup.select_one("p.location").get_text("|", strip=True).split("|")
                self.assertEqual([line for line in lines if line.startswith("📍")],
                                 ["📍 " + decorated["guest_address"]])
                self.assertEqual([line for line in lines if not line.startswith("📍")], expected)
                self.assertFalse(soup.select("[data-crm-description]"))

    def test_important_lists_only_filled_guest_facts(self):
        self.data["conditions"]["Заезд с"] = "14"
        self.data["conditions"]["С питомцами"] = "До 5 кг"
        soup = BeautifulSoup(k.apply_snapshot(self.page, self.data), "html.parser")
        self.assertEqual([li.text for li in soup.select(".guest-important li")],
                         ["Заезд с: 14:00", "С питомцами: До 5 кг"])

    def test_manual_price_projects_current_version_only(self):
        self.data["prices"] = dict(description="Цена за дом", groups=[dict(title="Домик", note="Двое",
            mode="rows", freeText="", rows=[dict(amount="777", period="июнь", note="Допместо <500>")])])
        soup = BeautifulSoup(k.apply_snapshot(self.page, self.data), "html.parser")
        self.assertIn("777₽ - июнь", soup.select_one("#prices").get_text())
        self.assertIn("Допместо <500>", soup.select_one("#prices").get_text())
        self.assertEqual(len(soup.select("#prices")), 1)
        self.data["prices"]["history"] = []
        with self.assertRaises(ValueError):
            k.apply_snapshot(self.page, self.data)

    def test_guest_copy_and_formatting_are_explicit_and_safe(self):
        data = {**self.data, "guest_description":"**Вид** *на море* [[u|курорт]] [Карта](https://example.com) <iframe>",
                "guest_nearby":"Рынок через дорогу"}
        result = k.apply_snapshot(self.page, data)
        soup = BeautifulSoup(result, "html.parser")
        block = soup.select_one("section[data-crm-description] article")
        self.assertEqual(block.strong.text, "Вид")
        self.assertEqual(block.em.text, "на море")
        self.assertEqual(block.u.text, "курорт")
        self.assertEqual(block.a["href"], "https://example.com")
        self.assertIsNone(block.find("iframe"))
        self.assertEqual(soup.find("h2", string="✔️ Рядом").parent.p.text, "Рынок через дорогу")
        self.assertIsNotNone(soup.select_one("[data-static-important]"))
        self.assertEqual(k.apply_snapshot(result, data), result)
        self.assertNotIn("Рынок через дорогу", k.apply_snapshot(result, {**data, "guest_nearby":""}))

    def test_private_or_other_hotel_never_replaces_published_files(self):
        for invalid in (dict(hotel_id="other"), dict(slug="other"), dict(reviews=[]), dict(media=[{
                **self.rows[0], "key": "media/hotels/other/photo-01.jpg"}])):
            with self.assertRaises(ValueError):
                k.apply_snapshot(self.page, {**self.data, **invalid})
        unknown = copy.deepcopy(self.rows[0])
        unknown["key"] = "media/hotels/" + k.SLUG + "/new.jpg"
        new_page = BeautifulSoup(k.apply_snapshot(self.page, {**self.data, "media":[unknown]}), "html.parser")
        self.assertIn("new.jpg", str(new_page.select_one(".media-group-frame")))

    def test_failed_fetch_does_not_replace_last_snapshot_or_html(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot, page = (Path(directory) / name for name in ("snapshot", "html"))
            snapshot.write_text("прежние тарифы")
            page.write_text("прежняя страница")
            with patch.object(k, "SNAPSHOT", snapshot), patch.object(k, "PAGE", page), \
                    patch.object(k, "urlopen", side_effect=TimeoutError), patch.object(sys, "argv", ["export", "--apply"]):
                with self.assertRaises(TimeoutError):
                    k.main()
            self.assertEqual(snapshot.read_text(), "прежние тарифы")
            self.assertEqual(page.read_text(), "прежняя страница")

    def test_direct_hotels_keep_separate_cards_and_prices(self):
        projects = {"sirius": "3390", "grant-apartments": "2801", "grant-hotel": "2820", "grant-cottages": "2811",
                    "femeli": "4829", "belyy-dom": "4081", "banan-i-funduk": "2849", "yuzhnoe-schaste": "5109", "aleksandriya": "4743",
                    "royal-riviera": "5296", "dzhanat": "5436", "villa-leona": "2755", "laym": "3554",
                    "tis-cottages": "3372", "tis-mini": "3381", "pegas": "2574"}
        ids = set()
        for name, post in projects.items():
            with self.subTest(name=name):
                slug, hotel, api = k.PROJECTS[name]
                self.assertTrue(slug.endswith("-" + post))
                self.assertTrue(k.is_crm_managed(slug))
                self.assertTrue(api.endswith("/" + name + "-layout"))
                ids.add(hotel)
                data = dict(self.data, hotel_id=hotel, slug=slug, guest_title=name, guest_summary="",
                            guest_highlights="", guest_description="Описание " + name,
                            conditions={**self.data["conditions"], "Уборка": None, "Условия": "внутреннее"},
                            media=[dict(self.rows[0], key=f"media/photobank/{hotel}/large/test.jpg"),
                                   dict(self.rows[1], kind="video", key=f"media/photobank/{hotel}/video/test.mp4")],
                            prices=dict(description="", groups=[dict(title="ЦЕНЫ 2027", note="будут известны в январе",
                                                                    mode="rows", freeText="", rows=[])]))
                page = (k.PAGE.parent.parent / slug / "index.html").read_text()
                result = k.apply_snapshot(page, data, slug)
                soup = BeautifulSoup(result, "html.parser")
                self.assertNotIn("Условия", data["conditions"])
                self.assertEqual(soup.h1.text, name)
                self.assertIn("Описание " + name, soup.select_one("[data-crm-description]").text)
                self.assertIn("будут известны в январе", soup.select_one("#prices").text)
                self.assertFalse(soup.select("#prices li, #supplemental-comments, #room-overviews"))
                self.assertEqual(len(soup.select(".hotel-media-section [data-crm-media-id]")), 2)
                self.assertEqual(k.apply_snapshot(result, data, slug), result)
                with self.assertRaises(ValueError):
                    k.apply_snapshot(page, dict(data, hotel_id=k.HOTEL), slug)
        self.assertEqual(len(ids), len(projects))

