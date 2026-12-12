from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from bs4 import BeautifulSoup

from kira_public_export import ROOT, apply_snapshot, snapshot_path
from published_hotel_layouts import fetch_layout, refresh


class PublishedLayoutsTest(unittest.TestCase):
    def test_partial_crm_gallery_keeps_existing_site_media_and_adds_new_file_once(self):
        slug = "sanni-houm-domiki-s-basseynom-4731"
        baseline = (ROOT / "hotels" / slug / "index.html").read_text(encoding="utf-8")
        layout = json.loads(snapshot_path(slug).read_text(encoding="utf-8"))
        new_id = "1c216f38-794f-49ac-b5b9-40d65142cbac"
        layout.pop("web_media", None)
        layout["media"] = layout["media"][:1] + [{
            "id": new_id, "key": f"media/hotels/{slug}/test-approved-photo.webp",
            "kind": "photo", "group": "",
        }]

        def media(html):
            page = BeautifulSoup(html, "html.parser")
            return Counter(map(str, page.select("img, video, iframe")))

        published = apply_snapshot(baseline, layout, slug, preserve_empty=True)
        self.assertFalse(media(baseline) - media(published))
        self.assertEqual(published.count(new_id), 1)
        refreshed = apply_snapshot(published, layout, slug, preserve_empty=True)
        self.assertEqual(refreshed.count(new_id), 1)

    def test_only_explicit_absence_uses_fallback(self):
        for headers in ({}, {"X-Hotel-Layout": "absent"}):
            error = HTTPError("https://example.test", 404, "Not Found", headers, None)
            with patch("published_hotel_layouts.urlopen", side_effect=error):
                if headers:
                    self.assertIsNone(fetch_layout("example"))
                else:
                    with self.assertRaises(HTTPError):
                        fetch_layout("example")

    def test_refresh_and_restore_the_previous_source(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            page = root / "example" / "index.html"
            page.parent.mkdir()
            page.write_text("Предыдущий источник", encoding="utf-8")
            snapshot = root / "cache" / "example.json"
            with (
                patch("published_hotel_layouts.published_snapshot_path", return_value=snapshot),
                patch("published_hotel_layouts.fetch_layout", side_effect=[{"v": 1}, {"v": 2}, None]),
                patch("published_hotel_layouts.apply_snapshot", side_effect=lambda html, data, *a, **k: html + str(data["v"])),
            ):
                for version in (1, 2):
                    refresh(page, apply=True)
                    self.assertEqual(page.read_text(encoding="utf-8"), f"Предыдущий источник{version}")
                refresh(page, apply=True)
                self.assertEqual(page.read_text(encoding="utf-8"), "Предыдущий источник")
                self.assertFalse(snapshot.exists())
                self.assertFalse(snapshot.with_suffix(".html").exists())

    def test_external_edit_is_preserved(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            page = root / "example" / "index.html"
            page.parent.mkdir()
            page.write_text("Новая правка", encoding="utf-8")
            snapshot = root / "example.json"
            snapshot.write_text("{}", encoding="utf-8")
            snapshot.with_suffix(".html").write_text("Исходник", encoding="utf-8")
            with (
                patch("published_hotel_layouts.published_snapshot_path", return_value=snapshot),
                patch("published_hotel_layouts.fetch_layout", return_value=None),
                patch("published_hotel_layouts.apply_snapshot", return_value="Последняя выгрузка"),
            ):
                with self.assertRaisesRegex(ValueError, "Страницу изменили"):
                    refresh(page, apply=True)
            self.assertEqual(page.read_text(encoding="utf-8"), "Новая правка")
