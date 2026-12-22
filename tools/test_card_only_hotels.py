"""Все объекты из реестра CRM публикуются по одному правилу."""
import asyncio
import io
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.error import HTTPError

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import kira_public_export as export
import watch_telegram_updates as watch


class CardPublicationTests(unittest.TestCase):
    def test_api_clear_is_not_a_failed_fetch(self):
        for name, (slug, hotel, api) in export.PROJECTS.items():
            with self.subTest(name=name), TemporaryDirectory() as folder:
                old = json.loads(export.snapshot_path(slug).read_text())
                original = (export.ROOT / "hotels" / slug / "index.html").read_text()
                before = BeautifulSoup(original, "html.parser")
                page = Path(folder, "hotels", slug, "index.html")
                page.parent.mkdir(parents=True)
                page.write_text(original)
                snapshot = Path(folder, slug + ".json")
                snapshot.write_text(json.dumps(old))
                empty = dict(old, guest_title=None, guest_address=None, prices=None,
                             media=[], groups=[], guest_summary=None, guest_description=None,
                             guest_highlights=None, guest_nearby=None)
                for field in ("web_media", "beach_text", "capacity_text"):
                    empty.pop(field, None)
                with patch.object(export, "ROOT", Path(folder)), patch.object(export, "SNAPSHOT", snapshot), \
                        patch.object(sys, "argv", ["export", "--hotel", name, "--apply"]), \
                        patch.object(export, "urlopen") as fetch:
                    fetch.side_effect = HTTPError(api, 404, "missing", None, None)
                    with self.assertRaises(HTTPError):
                        export.main()
                    self.assertEqual(page.read_text(), original)
                    self.assertEqual(json.loads(snapshot.read_text()), old)
                    fetch.side_effect = None
                    fetch.return_value = io.BytesIO(json.dumps(empty).encode())
                    export.main()
                    fetch.assert_called_with(api, timeout=20)
                self.assertEqual(json.loads(snapshot.read_text()), empty)
                after = BeautifulSoup(page.read_text(), "html.parser")
                self.assertEqual(after.h1.text, before.h1.text)
                self.assertEqual(after.select_one("p.location").text, before.select_one("p.location").text)
                self.assertFalse(after.select("#prices li, [data-crm-description], [data-crm-media-id], "
                                              ".hotel-card__gallery img, #room-overviews, #supplemental-comments"))
                self.assertEqual(page.read_text(), export.apply_snapshot(page.read_text(), empty, slug))

    def test_unmarked_upload_not_implicitly_published_and_deleted_files_stay_deleted(self):
        existing = dict(id="old", key="media/photobank/h/large/one.jpg")
        new = dict(id="new", key="media/photobank/h/large/two.jpg")
        removed = dict(id="removed", key="media/hotels/h/removed.jpg")
        imported = dict(id="imported", key="media/hotels/h/new.jpg")
        data = dict(media=[imported, new, existing], prices=None)
        result = export.filter_bank_uploads(data, dict(media=[existing, removed], prices={"old": True}))
        self.assertEqual(result, dict(media=[imported, existing], prices=None))
        self.assertEqual(export.filter_bank_uploads(data, {})["media"], [imported])

    def test_watch_and_audit_ignore_card_hotels_but_still_recognize_posts(self):
        slugs = list(export.HOTELS_BY_SLUG) + ["ordinary"]
        rows = [dict(source_kind="hotel", source_channel="abhazbooking", slug=slug,
                     source_message_id=i, title='"Объект ' + str(i) + '"') for i, slug in enumerate(slugs, 1)]
        with patch.object(watch, "load_catalog_payload", return_value={"listings": rows}), \
                patch.object(watch, "load_state", return_value={}):
            self.assertEqual([item.slug for item in watch.load_watch_items()], ["ordinary"])
            known = watch.load_known_sources()
        self.assertEqual(known.hotel_message_ids, set(range(1, len(slugs) + 1)))

        async def posts(*args, **kwargs):
            for i, title in enumerate(['«Объект 1»', 'Новый год «Объект 1»'], 100):
                yield SimpleNamespace(id=i, message=title + "\n📍Гагра\n👥 Двое\n✔ цены")

        client = SimpleNamespace(get_entity=AsyncMock(), iter_messages=posts)
        found = asyncio.run(watch.scan_new_hotel_objects(client, known, limit=2, days=0, after_known=False))
        self.assertEqual([(obj.message_id, obj.matched_slug) for obj in found], [(101, None)])

    def test_full_regina_header_replaces_all_old_lines_and_handles_clear(self):
        slug, _, _ = export.PROJECTS["regina-second"]
        data = json.loads(export.snapshot_path(slug).read_text())
        data.update(guest_title='«Регина» второй корпус', guest_address='Лдзаа, ул. Рыбзаводская, 31',
                    beach_text='🏖️ 5 минут <пешком>', capacity_text='До 6 гостей')
        source = (export.ROOT / 'hotels' / slug / 'index.html').read_text()
        page = export.apply_snapshot(source, data, slug)
        soup = BeautifulSoup(page, "html.parser")
        self.assertEqual(soup.h1.text, data["guest_title"])
        self.assertEqual(soup.select_one("p.location").get_text("|"),
                         "📍 Лдзаа, ул. Рыбзаводская, 31|🏖️ 5 минут <пешком>|👥 До 6 гостей")
        self.assertEqual(page, export.apply_snapshot(page, data, slug))
        cleared = export.apply_snapshot(page, dict(data, guest_address=None, beach_text=None), slug)
        self.assertEqual(BeautifulSoup(cleared, "html.parser").select_one("p.location").text, "👥 До 6 гостей")
        with self.assertRaises(ValueError):
            export.apply_snapshot(page, dict(data, guest_title=None), slug)
