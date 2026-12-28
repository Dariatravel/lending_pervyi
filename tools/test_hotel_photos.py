import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare_hotel_photos import PagePhotos, HERO, GRID
from prepare_large_galleries import prepare
from hotel_photos import BUCKET, candidates, ensure_photos, photo_key, web_key
from media_urls import LEGACY_MEDIA_BASE, YANDEX_MEDIA_BASE
from catalog_crm_media import add_photo_sizes


HOTEL = "10000000-0000-4000-8000-000000000001"
PHOTO = f"media/photobank/{HOTEL}/large/" + "a" * 64 + ".jpg"
LEGACY = "media/hotels/hotel/supplemental/block-2/photo-01.jpg"
ETAG = '"tag"'


class Bucket:
    def __init__(self):
        self.put = {}
        self.read = []

    def get_object(self, Bucket, Key, IfMatch):
        assert Bucket == BUCKET and IfMatch == ETAG
        self.read.append(Key)
        blob = io.BytesIO()
        Image.new("RGB", (800, 400), "green").save(blob, format="JPEG")
        blob.seek(0)
        return {"Body": blob}

    def put_object(self, Bucket, Key, Body, ContentType, **kw):
        assert ContentType == "image/webp" and Bucket == BUCKET
        self.put[Key] = Body


class AdaptivePhotos(unittest.TestCase):
    def test_broken_legacy_set_uses_jpeg_only(self):
        jpg = YANDEX_MEDIA_BASE + "/" + LEGACY
        variant = jpg.replace(".jpg", "-480.webp")
        markup = (f'<link rel="preload" as="image" href="{variant}">'
                  f'<picture><source srcset="{variant}"><img src="{jpg}" alt="a &amp; b" '
                  f'srcset="{variant} 480w" sizes="80vw"></picture>')
        page = PagePhotos(markup)
        self.assertEqual(page.render({LEGACY: candidates(LEGACY, ETAG)}), markup)
        fallback = BeautifulSoup(page.render({}), "html.parser")
        self.assertFalse(fallback.select("link, source, img[srcset], img[sizes]"))
        self.assertEqual(fallback.img["src"], jpg)
        self.assertEqual(fallback.img["alt"], "a & b")

    def test_deadline_keeps_existing_files_and_defers_unfinished(self):
        client = Bucket()
        variants = candidates(LEGACY, ETAG)
        available = dict.fromkeys([LEGACY, PHOTO, *variants], ETAG)
        result = ensure_photos(client, [LEGACY, PHOTO], available, budget=0)
        self.assertEqual(result, {LEGACY: variants})
        self.assertFalse(client.read)

    def test_existing_sizes_and_retry_only_missing(self):
        client = Bucket()
        variants = candidates(LEGACY, ETAG)
        available = {LEGACY: ETAG, variants[0]: "old", variants[1]: "old"}
        with patch.object(client, "put_object", side_effect=OSError):
            self.assertEqual(ensure_photos(client, [LEGACY], available), {})
        self.assertEqual(ensure_photos(client, [LEGACY], available), {LEGACY: variants})
        self.assertEqual(list(client.put), [variants[2]])
        self.assertEqual(Image.open(io.BytesIO(client.put[variants[2]])).size, (800, 400))
        available[variants[2]] = "ready"
        client.read.clear()
        ensure_photos(client, [LEGACY], available)
        self.assertFalse(client.read)

    def test_full_batch_uses_public_jpeg_and_separate_versions(self):
        client = Bucket()
        batch = [PHOTO.replace("a"*64, char*64) for char in "abcdef"]
        result = ensure_photos(client, batch + batch, dict.fromkeys(batch, ETAG))
        self.assertCountEqual(client.read, batch)
        self.assertEqual(len(client.put), 18)
        self.assertNotEqual(candidates(PHOTO, "old"), result[PHOTO])
        self.assertEqual(Image.open(io.BytesIO(client.put[result[PHOTO][0]])).size, (480, 240))
        for key in [PHOTO.replace("/large/", "/original/"), PHOTO.replace(".jpg", ".mp4"),
                    "media/hotels/../private.jpg", "media/photobank/private/large/a.jpg"]:
            self.assertIsNone(photo_key(LEGACY_MEDIA_BASE + "/" + key))

    def test_cover_preload_thumbs_and_gallery(self):
        url = LEGACY_MEDIA_BASE + "/" + PHOTO
        old = YANDEX_MEDIA_BASE + "/" + LEGACY
        html = (f'<link rel="preload" as="image" href="{url}"><div class="hotel-card__main-photo">'
                f'<img src="{url}" alt="a > b"></div><div class="hotel-card__thumbs"><img src="{old}"></div>'
                f'<div class="media-grid"><img data-crm-original-key="{PHOTO}" src="one.webp">'
                f'<video poster="{url}"></video></div><img src="https://elsewhere.test/test.jpg">')
        page = PagePhotos(html)
        self.assertEqual(page.keys, {LEGACY, PHOTO})
        self.assertEqual(page.render({}), html)
        ready = {k: candidates(k, ETAG) for k in page.keys}
        text = page.render(ready)
        self.assertEqual(PagePhotos(text).render(ready), text)
        doc = BeautifulSoup(prepare(text), "html.parser")
        self.assertEqual(doc.link["imagesrcset"], doc.img["srcset"])
        self.assertEqual(doc.link["imagesizes"], HERO)
        self.assertIn("180px", doc.select_one(".hotel-card__thumbs img")["sizes"])
        gallery = doc.select_one(".media-grid img")
        self.assertEqual(gallery["data-gallery-srcset"], doc.img["srcset"])
        self.assertEqual(gallery["data-gallery-src"], "one.webp")
        self.assertEqual(gallery["sizes"], GRID)
        self.assertFalse(doc.video.has_attr("srcset"))
        self.assertFalse(doc.select("img")[-1].has_attr("srcset"))

    def test_catalog_attachments_match_exact_webp(self):
        client = Bucket()
        cache = {"p": {"key": PHOTO}}
        item = {"id": "p", "key": web_key(PHOTO, ETAG), "kind": "photo"}
        stale = {**item, "key": web_key(PHOTO, "old")}
        with patch("catalog_crm_media.inventory", return_value={PHOTO: ETAG}):
            add_photo_sizes(client, {"/hotels/hotel/": [item, stale]}, cache)
        self.assertTrue(item.get("responsive"))
        self.assertNotIn("responsive", stale)
