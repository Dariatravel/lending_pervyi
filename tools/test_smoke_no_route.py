import io
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from pathlib import Path
import tempfile

try:
    import check_supplemental_media_prod as media
    import webmaster_recommended_pages_check as pages
except ImportError:
    from tools import check_supplemental_media_prod as media
    from tools import webmaster_recommended_pages_check as pages


class NetworkTest(unittest.TestCase):
    def test_media(self):
        pairs = [("test", f"https://example.invalid/{i}.jpg") for i in range(1288)]
        for reason, count in [("[Errno 101] Network is unreachable", 16), ("timeout", 1288)]:
            with patch.object(sys, "argv", ["test"]), patch.object(
                media, "collect_urls", return_value=pairs
            ), patch.object(media.time, "sleep"), patch.object(
                media, "probe_once", return_value=(0, reason, 0, b"")
            ) as probe, redirect_stdout(io.StringIO()) as out:
                self.assertEqual(media.main(), 1)
                self.assertEqual(probe.call_count, count * (1 + len(media.RETRY_DELAYS)))
                self.assertEqual("Не проверено файлов: 1272" in out.getvalue(), count == 16)

    def test_pages(self):
        row = dict(status=0, path="/", title="", ms=10, error="[Errno 101]")
        with tempfile.TemporaryDirectory() as folder, patch.object(
            pages, "ROOT", Path(folder)
        ), patch.object(pages, "OUT_PATH", Path(folder) / "report"), patch.object(
            pages, "load_paths", return_value=["/"] * 14
        ), patch.object(pages, "check", return_value=row) as check, patch.object(
            pages.time, "sleep"
        ), patch.object(sys, "argv", ["test", "--strict"]), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(pages.main(), 1)
            self.assertEqual(check.call_count, 9)
            self.assertIn("Не проверено страниц: 11", out.getvalue())

    def test_partial_media_and_recovery(self):
        pairs = [("test", f"https://example.invalid/{i}.jpg") for i in range(48)]
        for bad, expected, code in [(range(16, 32), 32, 1), (range(17, 32), 48, 1), ([], 48, 0)]:
            def probe(url):
                if int(url.split("/")[-1][:-4]) in bad:
                    return 0, "[Errno 101]", 0, b""
                return 206, "image/jpeg", 123, bytes.fromhex("ffd8ffe0")

            with patch.object(sys, "argv", ["test"]), patch.object(
                media, "collect_urls", return_value=pairs
            ), patch.object(media, "probe_bytes", side_effect=probe) as requests, redirect_stdout(io.StringIO()):
                self.assertEqual(media.main(), code)
                self.assertCountEqual([c.args[0] for c in requests.call_args_list],
                                      [url for _, url in pairs[:expected]])

    def test_partial_pages_and_recovery(self):
        paths = [f"/{i}" for i in range(14)]
        for bad, count, code, flags in [
            ([2, 3, 4], 5, 1, ["--strict"]), ([2, 3, 5, 6], 14, 1, ["--strict"]),
            ([], 14, 0, ["--strict"]), ([2, 3, 4], 5, 1, [])
        ]:
            def check(path):
                fail = int(path[1:]) in bad
                return dict(status=0 if fail else 200, error="[Errno 101]" if fail else "",
                            path=path, title="ok", canonical=path, noindex=False, ms=1)

            with tempfile.TemporaryDirectory() as folder, patch.object(
                pages, "ROOT", Path(folder)
            ), patch.object(pages, "OUT_PATH", Path(folder) / "report"), patch.object(
                pages, "load_paths", return_value=paths
            ), patch.object(pages, "check", side_effect=check) as calls, patch.object(
                pages.time, "sleep"
            ), patch.object(sys, "argv", ["test"] + flags), redirect_stdout(io.StringIO()):
                self.assertEqual(pages.main(), code)
                self.assertEqual([c.args[0] for c in calls.call_args_list],
                                 [p for i, p in enumerate(paths[:count]) for _ in range(3 if i in bad else 1)])

    def test_no_media(self):
        with patch.object(sys, "argv", ["test"]), patch.object(
            media, "collect_urls", return_value=[]
        ), redirect_stdout(io.StringIO()):
            self.assertEqual(media.main(), 1)
