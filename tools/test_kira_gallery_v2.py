import json
import sys
import unittest
from unittest.mock import patch
from pathlib import Path
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import kira_public_export as export


class GalleryV2Test(unittest.TestCase):
    def test_private_conditions_are_dropped_from_legacy_exports_for_every_hotel(self):
        for slug in export.HOTELS_BY_SLUG:
            with self.subTest(slug=slug):
                path = export.snapshot_path(slug)
                data = json.loads((path if path.exists() else export.SNAPSHOT).read_text())
                if not path.exists():
                    data.update(slug=slug, hotel_id=export.HOTELS_BY_SLUG[slug], media=[], groups=[], web_media={})
                for label in ("Правила проживания", "Условия", "Условия предоплаты", "Условия отмены"):
                    data["conditions"][label] = "PRIVATE-CARD-ONLY"
                clean = export.validate(data, slug)
                self.assertNotIn("PRIVATE-CARD-ONLY", json.dumps(clean))
                self.assertIn("Заезд с", clean["conditions"])

    def test_card_only_pages_drop_old_gallery_and_prices_on_first_export(self):
        for slug in export.HOTELS_BY_SLUG:
            with self.subTest(slug=slug):
                data = json.loads(export.SNAPSHOT.read_text())
                data.update(slug=slug, hotel_id=export.HOTELS_BY_SLUG[slug], media=[],
                            groups=[], prices=None, web_media={}, guest_description="Описание CRM",
                            guest_highlights=None, guest_nearby=None, guest_summary=None)
                source = (export.ROOT / "hotels" / slug / "index.html").read_text()
                page = BeautifulSoup(export.apply_snapshot(source, data, slug), "html.parser")
                self.assertFalse(page.select(".hotel-media-section img, .hotel-media-section video, .hotel-card__gallery img"))
                self.assertFalse(page.select(".benefit-grid article:not(.guest-important) li, [data-crm-summary]"))
                self.assertFalse(page.select("#prices li, #supplemental-comments, #room-overviews"))
                self.assertIn("Описание CRM", page.get_text())

    def test_catalog_rebuild_skips_every_crm_page_even_without_snapshot(self):
        import rebuild_from_supabase as rebuild

        for slug in export.HOTELS_BY_SLUG:
            with self.subTest(slug=slug), patch.object(rebuild, "resolve_site_page_path") as resolve:
                rebuild.update_hotel_page({"slug": slug})
                resolve.assert_not_called()

    def test_rebuild_from_legacy_and_crm_files(self):
        data = json.loads(export.SNAPSHOT.read_text())
        data["conditions"]["Уборка"] = "Раз в неделю"
        data.update(guest_summary="Тихий двор", guest_highlights="Балкон", groups=[{"title":"Номера", "badge":"Внутри"}])
        def photo(uid, name):
            return dict(id=uid, kind="photo", key=f"media/photobank/{export.HOTEL}/large/{name}.jpg", group="Номера")
        old_id = "20d2024d-4898-4ca2-9ea8-c18b1335657f"
        new_id = "791cc692-1018-412a-9201-e51a4450cf64"
        data["web_media"] = {}
        data["media"] = [photo(new_id,"new"), photo(old_id,"existing")]
        page = export.apply_snapshot(export.PAGE.read_text(), data)
        soup = BeautifulSoup(page, "html.parser")
        files = soup.select(".media-group-frame img")
        self.assertEqual([i["data-crm-media-id"] for i in files], [new_id, old_id])
        self.assertTrue(files[0]["src"].endswith("/large/new.jpg"))
        self.assertTrue(files[1]["src"].endswith("/large/existing.jpg"))
        self.assertEqual(soup.select_one(".media-group-card h3").find_previous_sibling().text,"Внутри")
        self.assertEqual(soup.select_one("[data-crm-summary] p").text,"Тихий двор")
        self.assertIn("Балкон",soup.select_one(".benefit-grid").get_text())
        self.assertEqual(page,export.apply_snapshot(page,data))
        data["media"][0]["group"] = "Номер, цена за троих"
        data["groups"] = []
        fallback = BeautifulSoup(export.apply_snapshot(page, data), "html.parser")
        self.assertEqual([b.text for b in fallback.select(".media-group-badge")], ["Обзор номера"])
        self.assertEqual(fallback.find("h3", string="Номер").find_previous_sibling().text, "Обзор номера")
        data["groups"] = [dict(title="Номер, цена за троих",badge="Внутри номера")]
        manual = BeautifulSoup(export.apply_snapshot(page, data), "html.parser")
        self.assertEqual([b.text for b in manual.select(".media-group-badge")], ["Внутри номера"])

    def test_regeneration_replaces_generated_summary_and_clears_stale_nearby(self):
        data = json.loads(export.SNAPSHOT.read_text())
        data["conditions"]["Уборка"] = None
        # Данные CRM меняются: нужный для сценария раздел задаём явно.
        data.update(guest_summary="Новая сводка", guest_highlights=None, guest_nearby=None,
                    guest_description="Тихий двор.\n\n✔️ Рядом\nНовый ориентир.",
                    media=[], web_media={}, groups=[])
        source = export.PAGE.read_text().replace('<section class="section hotel-media-section',
            '<section class="section hotel-site-concept__detail-section"><article><h2>Об объекте</h2>'
            '<div class="paragraph-blocks">Старое</div></article></section>'
            '<section class="section hotel-site-concept__detail-section"><article><h2>✔️ Рядом</h2>'
            '<div class="paragraph-blocks">Устаревший ориентир.</div></article></section>'
            '<section class="section hotel-media-section', 1)
        page = export.apply_snapshot(source, data)
        soup = BeautifulSoup(page, "html.parser")
        self.assertEqual(len(soup.find_all("h2", string="Об объекте")), 1)
        self.assertNotIn("Старое", soup.select_one(".hotel-site-concept__detail-main").text)
        self.assertEqual(len(soup.select("[data-crm-summary]")), 1)
        self.assertIn("Новый ориентир.", soup.get_text())
        self.assertNotIn("Устаревший ориентир.", soup.get_text())
        # Отдельное поле пусто, но описание само содержит актуальный раздел «Рядом».
        self.assertEqual(sum(h.get_text(strip=True).strip("✔️: ").casefold() == "рядом"
                             for h in soup.select("[data-crm-description] h2")), 1)
        self.assertFalse(any(h.get_text(strip=True).strip("✔️: ").casefold() == "рядом"
                             for h in soup.select("section:not([data-crm-description]) > article > h2")))
