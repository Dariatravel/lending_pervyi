import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from catalog_crm_media import build_manifest, site_paths


class CatalogMediaTest(unittest.TestCase):
    def test_converts_unselected_uploads_but_only_publishes_opt_in(self):
        hotel = "10000000-0000-4000-8000-000000000001"
        prefix = f"media/photobank/{hotel}/"
        photo = {"id": "photo", "hotel_id": hotel, "kind": "photo", "etag": "1",
                 "key": prefix + "large/" + "a" * 64 + ".jpg",
                 "site_publish_requested": False, "slugs": ["hotel"]}
        video = {**photo, "id": "video", "kind": "video", "key": prefix + "video/test.mov",
                 "site_publish_requested": True, "slugs": ["hotel"]}
        seen = []

        def convert(data, previous, require_format):
            self.assertTrue(require_format)
            seen.extend(row["id"] for row in data["media"])
            return {"photo": prefix + "web-v1/" + "b" * 64 + ".webp",
                    "video": prefix + "web-v1/" + "c" * 64 + ".webm"}

        catalog = {"hotel": "/hotels/hotel/", "other": "/hotels/other/"}
        cache, publication = build_manifest([photo, video], {}, catalog, convert)
        self.assertCountEqual(seen, ["photo", "video"])
        self.assertEqual([item["kind"] for item in publication["/hotels/hotel/"]], ["video"])
        seen.clear()
        video["slugs"].append("other")
        photo["site_publish_requested"] = True
        _, updated = build_manifest([photo, video], cache, catalog, convert)
        self.assertEqual(seen, [])
        self.assertEqual([item["kind"] for item in updated["/hotels/hotel/"]], ["photo"])

    def test_sitemap_includes_objects_outside_pilot(self):
        catalog = site_paths(Path(__file__).resolve().parents[1] / "sitemap.xml")
        self.assertGreater(len(catalog), 200)


if __name__ == "__main__":
    unittest.main()
