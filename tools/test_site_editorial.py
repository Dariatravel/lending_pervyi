"""Local public-site integration tests. No network, writes or real accounts."""
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import deploy_site_to_yandex as deploy
import site_editorial_feed as feed
import site_editorial_pages as pages

ROYAL = "royal-rivera-otel-s-basseynom-i-pitaniem-5296"
DOLPHIN = "delfinariy-v-abhazii-gagra"
SET = "new-year-winter"
FIRST = "2027-01-09"
LAST = "2027-01-15"


def doc(text):
    return {"type": "doc", "content": [{"type": "paragraph", "content": [
        {"type": "text", "text": text}
    ]}]}


def item(kind, slug, title, **values):
    row = dict(kind=kind, slug=slug, title=title, badge="", seo="", intro=doc("Коротко о поездке"),
               body=doc("Отдых у моря"), location="", offer_text="", category="", tags="", cover="",
               on_hotel=False, special=False, in_catalog=False, from_day=None, until_day=None,
               hotel=None, related=[], cards=[], collections=[], media=[], article_day=None,
               colors=["#4f7d6c", "#294a3d", "#ffffff"])
    row.update(values)
    return row


def photo(n):
    return {"kind": "photo", "url": feed.CDN + f"hotels/anait-gostevoy-dom-5049/photo-{n:02d}.jpg"}


def sample():
    media = [photo(1), photo(2), {
        "kind": "video", "url": feed.CDN + "videos/hotels/anait-gostevoy-dom-5049/video-01.mp4"}]
    return {"version": 1, "hidden": [], "items": [
        item("post", "winter", "Роял Ривьера · Бархатная зима", hotel=ROYAL, location="Гагра",
             intro=doc("Три ночи на берегу моря"), body=doc("В праздничную программу включены ужин и экскурсия."),
             from_day="2026-12-01", until_day=FIRST, badge="Каникулы", media=media, in_catalog=True,
             special=True, on_hotel=True, offer_text="Стоимость по запросу", collections=[SET]),
        item("post", "leona", "Новый год в Вилле Леона", location="Гагра", collections=[SET],
             media=[photo(3)], until_day=LAST),
        item("collection", SET, "Новый год 2027"),
        item("article", "family-travel", "Семейный отдых", article_day="2026-12-30",
             category="С детьми", minutes=2, media=[photo(4)])
    ]}


def page(output, path):
    return BeautifulSoup(output[pages.key(path)].decode(), "html.parser")


class PublicSiteTests(unittest.TestCase):
    def test_calendar_and_placements_on_real_templates(self):
        data = sample()
        output = pages.render(ROOT, data, day=FIRST)
        home = page(output, "/")
        self.assertEqual(len(home.select(".ed-general .ed-post")), 1)
        self.assertFalse(home.select("#catalog-grid .ed-post"))
        self.assertTrue(home.select_one('.site-concept__filter-pills a[href="/posts/"]'))
        self.assertNotIn(pages.CATALOG, output)
        self.assertIn(f"hotels/{ROYAL}/index.html", output)
        self.assertEqual(len(page(output, "/posts/").select(".ed-post")), 1)
        collection = page(output, f"/podborki/{SET}/")
        self.assertEqual(len(collection.select(".catalog-card")), 2)
        self.assertIsNone(collection.select_one('a[href^="/hotels/"]'))
        self.assertEqual(collection.main["data-ed-through"], LAST)
        self.assertEqual(len(collection.select(".ed-label")), 1)
        self.assertIn("110deg", collection.select_one(".ed-label")["style"])
        self.assertEqual(len(collection.select(".ed-post:first-child img")), 2)
        self.assertTrue(collection.select_one("video"))
        self.assertIsNone(page(output, "/posts/winter/").select_one(".ed-label"))
        self.assertIn("Стоимость по запросу", page(output, "/posts/winter/").text)
        self.assertEqual(output, pages.render(ROOT, data, day=FIRST))
        for day in ("2027-01-10", LAST):
            out = pages.render(ROOT, data, previous=data, day=day)
            section = page(out, f"/podborki/{SET}/")
            self.assertEqual(len(section.select(".ed-post")), 1)
            self.assertNotIn("Ривьера", section.text)
            self.assertIn("noindex", out["posts/winter/index.html"].decode())
            self.assertNotIn("Стоимость по запросу", out["posts/winter/index.html"].decode())
        end = pages.render(ROOT, data, previous=data, day="2027-01-16")
        self.assertNotIn(SET, end.get(pages.INDEX, b"").decode())
        self.assertNotIn(SET, end["sitemap.xml"].decode())
        self.assertIn("noindex", end[f"podborki/{SET}/index.html"].decode())

    def test_untimed_post_and_explicit_hotel(self):
        data = sample()
        data["items"][2]["cards"] = [ROYAL]
        data["items"][1]["until_day"] = None
        out = pages.render(ROOT, data, day="2029-01-01")
        section = page(out, f"/podborki/{SET}/")
        self.assertEqual(len(section.select(".catalog-card")), 2)
        self.assertTrue(section.select_one(f'a[href="/hotels/{ROYAL}/"]'))
        self.assertNotIn("data-ed-through", section.main.attrs)
        self.assertTrue(page(out, "/podborki/").select_one('a[href="/podborki/mezhsezon/"]'))

    def test_existing_article_rich_content_no_duplicates(self):
        data = sample()
        article = data["items"][-1]
        article.update(slug=DOLPHIN, title="Дельфинарий", article_day=None, media=[], minutes=3,
                       seo="Отдых с детьми", on_hotel=True, related=[ROYAL])
        article["body"] = doc("🐬 <script>alert('example')</script>")
        article["body"]["content"][0]["content"][0]["marks"] = [
            {"type": "strong"}, {"type": "em"}, {"type": "siteLink", "attrs": {"path": "/blog/"}}]
        out = pages.render(ROOT, data, day=FIRST)
        article_page = page(out, f"/blog/{DOLPHIN}/")
        self.assertIn("Чтение: 3 мин.", article_page.text)
        self.assertTrue(article_page.select_one(".blog-article__cover-inline"))
        self.assertTrue(article_page.select_one(".blog-source"))
        self.assertIn("🐬 <script>", article_page.select_one(".blog-article__content a em strong").text)
        self.assertFalse(article_page.select(".blog-article__content script"))
        self.assertIn("2026-08-27", str(article_page.select_one(".blog-article__meta-row")))
        self.assertEqual(article_page.select_one('meta[name="description"]')["content"], "Отдых с детьми")
        self.assertTrue(page(out, f"/hotels/{ROYAL}/").select_one(".ed-hotel .blog-card"))
        self.assertEqual(len(page(out, "/blog/").select(f'.blog-card h3 a[href="/blog/{DOLPHIN}/"]')), 1)
        self.assertEqual(len([x for x in json.loads(out[pages.BLOG]) if x["slug"] == DOLPHIN]), 1)

    def test_hidden_and_empty_feed_restore_originals(self):
        data = sample()
        data["hidden"] = [{"kind": "collection", "slug": "mezhsezon"},
                          {"kind": "article", "slug": DOLPHIN}]
        out = pages.render(ROOT, data, day=FIRST)
        self.assertNotIn("/podborki/mezhsezon/", out[pages.INDEX].decode())
        self.assertIn("/podborki/mezhsezon-5509/", out[pages.INDEX].decode())
        self.assertNotIn(DOLPHIN, out[pages.BLOG].decode())
        self.assertIn("noindex", out[f"blog/{DOLPHIN}/index.html"].decode())
        restored = pages.render(ROOT, pages.EMPTY, previous=data, day=FIRST)
        self.assertNotIn("index.html", restored)
        self.assertNotIn(pages.INDEX, restored)
        self.assertNotIn(pages.BLOG, restored)
        self.assertNotIn(f"blog/{DOLPHIN}/index.html", restored)
        self.assertIn("noindex", restored["blog/family-travel/index.html"].decode())
        self.assertIn("noindex", restored["posts/winter/index.html"].decode())
        self.assertEqual(feed.latest(data, lambda: pages.EMPTY), pages.EMPTY)

    def test_reject_bad_feed_as_one_unit(self):
        prior = sample()
        for change in ({"slug": "../index"}, {"badge": None}, {"colors": ["red"] * 3},
                       {"media": [{"kind": "photo", "url": "https://other.invalid/example.jpg"}]},
                       {"media": [{"kind": "photo", "url": feed.CDN + "%2e%2e/example.jpg"}]},
                       {"until_day": "2027-02-31"}, {"body": {"type": "doc", "content": []}}):
            bad = sample()
            bad["items"][0].update(change)
            self.assertIs(feed.latest(prior, lambda: bad), prior)
        bad = sample()
        bad["items"][0]["body"]["content"][0]["content"][0]["marks"] = [
            {"type": "siteLink", "attrs": {"path": "//elsewhere.invalid/"}}]
        self.assertIs(feed.latest(prior, lambda: bad), prior)
        self.assertIs(feed.latest(prior, lambda: dict(prior, version=2)), prior)
        self.assertIs(feed.latest(prior, Mock(side_effect=TimeoutError)), prior)
        with self.assertRaises(RuntimeError):
            feed.latest(None, Mock(side_effect=TimeoutError))

    def test_offline_build_and_upload_without_writing_checkout(self):
        data = sample()
        fake = Mock()
        fake.get_object.side_effect = [{"Body": io.BytesIO(pages.encoded(data))}, {"Body": io.BytesIO(b"[]")}]
        out = {}
        with patch.object(pages, "latest", side_effect=lambda previous: previous), \
             patch.object(pages, "moscow_day", return_value=FIRST):
            pages.publish(ROOT, fake, "test", [], out.update)
        self.assertNotIn(feed.STATE, out)
        self.assertIn("posts/winter/index.html", out)
        deploy.upload(fake, "test", [ROOT / "index.html"], dry_run=False, overlay=out)
        targets = [call.args[2] for call in fake.upload_fileobj.call_args_list]
        self.assertEqual(sorted(targets), sorted(out))
        fake.upload_file.assert_not_called()
        self.assertFalse((ROOT / "posts/winter/index.html").exists())

    def test_existing_article_keeps_its_own_cover_and_source(self):
        slug = "kak-posmotret-abhaziyu-do-poezdki"
        row = item("article", slug, "Веб-камеры", minutes=4)
        out = pages.render(ROOT, dict(pages.EMPTY, items=[row]), day=FIRST)
        doc = page(out, "/blog/" + slug + "/")
        self.assertIn("2488.jpg", doc.select_one(".blog-article__cover-inline")["src"])
        self.assertIn("/2488", doc.select_one(".blog-source a")["href"])
        self.assertNotIn("/2481", str(doc.select_one(".blog-source")))

    def test_collection_slug_conflict_does_not_replace_a_telegram_or_filter_page(self):
        for slug in ("novyy-god-2027", "basseyn-vse-varianty"):
            data = sample()
            data["items"][2].update(slug=slug, cards=[ROYAL])
            with self.assertRaisesRegex(ValueError, "Адрес .* уже занят"):
                pages.render(ROOT, data, day=FIRST)
            hidden = {"version": 1, "items": [], "hidden": [{"kind": "collection", "slug": slug}]}
            with self.assertRaisesRegex(ValueError, "Адрес .* уже занят"):
                pages.render(ROOT, data, previous=hidden, day=FIRST)
            with self.assertWarnsRegex(UserWarning, "Пропущена подборка CRM"):
                out = pages.render(ROOT, data, previous=data, day=FIRST)
            self.assertNotIn(f"podborki/{slug}/index.html", out)
            self.assertIn("posts/winter/index.html", out)

    def test_partial_publish_cannot_leave_live_orphan_links(self):
        class Store:
            class exceptions:
                class NoSuchKey(Exception):
                    pass

            def __init__(self):
                self.keys = {}

            def get_object(self, Bucket, Key):
                if Key not in self.keys:
                    raise self.exceptions.NoSuchKey
                return {"Body": io.BytesIO(self.keys[Key])}

            def put_object(self, **args):
                self.keys[args["Key"]] = args["Body"]

        store = Store()
        routes = {}

        def interrupted(overlay):
            routes["posts/winter/index.html"] = overlay["posts/winter/index.html"]
            raise OSError("interrupted")

        with patch.object(pages, "latest", side_effect=[sample(), pages.EMPTY]), \
             patch.object(pages, "moscow_day", return_value=FIRST):
            with self.assertRaises(OSError):
                pages.publish(ROOT, store, "test", [], interrupted)
            self.assertNotIn(feed.STATE, store.keys)
            self.assertIn(b"/posts/winter/", store.keys[feed.PENDING])
            pages.publish(ROOT, store, "test", [], routes.update)
        self.assertIn(b"noindex", routes["posts/winter/index.html"])
        self.assertEqual(json.loads(store.keys[feed.PENDING]), [])

    def test_uploaded_crm_photos_and_video_and_no_untrusted_keys(self):
        data = sample()
        base = "https://storage.yandexcloud.net/abhazbereg-media/ads/"
        photo_url = base + "photo/" + "a" * 64 + "/large.jpg"
        video_url = base + "video/066551c3-a730-4fc6-a87b-b5b0322e0c02.mp4"
        data["items"][0]["media"] = [{"kind": "photo", "url": photo_url}, {"kind": "video", "url": video_url}]
        data["items"][-1]["media"] = [{"kind": "photo", "url": photo_url}]
        out = pages.render(ROOT, data, day=FIRST)
        row = next(r for r in json.loads(out[pages.BLOG]) if r["slug"] == "family-travel")
        self.assertTrue(row["direct_image"] and row["editorial"])
        self.assertEqual(row["image"], photo_url)
        post = page(out, "/posts/winter/")
        self.assertEqual(post.select_one(".ed-gallery img")["src"], photo_url)
        self.assertEqual(post.select_one("video")["src"], video_url)
        for key in ["upload/a.mp4", "photo/a/large.jpg", "video/../video.mp4", "private/photo.jpg"]:
            with self.assertRaises(ValueError):
                feed.media_url(base + key, "photo")
        self.assertIn('data-editorial="crm"', pages.render(ROOT, data, day=FIRST)[pages.INDEX].decode())
